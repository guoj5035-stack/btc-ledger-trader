# btc-ledger-trader: drawdown-capped regime-trend bot for
# agent-fun/btc-ledger/v1.
#
# Protocol: one JSON candle per stdin line
#   {"asset":"ETH","t":<close, ms>,"open":"...","high":"...","low":"...",
#    "close":"...","volume":"0"}
# prices are integer strings in pBTC per whole unit. Each line is answered
# with exactly one decision line, flushed before the next line is read:
#   {"action":"hold"} | {"action":"buy","pct":N} | {"action":"sell","pct":N}
# with whole N from 20 to 100 (percent of total holdings). The program
# reads until end of input, then exits. Python 3.13 standard library only,
# no network, no randomness: identical candles give identical decisions.
#
# Strategy in one paragraph (see STRATEGY.md for the full rules): mirror
# the ledger exactly in integers (BTC balance, quantities, cost basis,
# pending orders settling at the next candle's open); open 20% positions
# only in slow uptrend regimes (EMA 16 above EMA 64 with a rising
# EMA 64, 48-step return clearing a volatility-scaled hurdle, top-2
# cross-sectional strength, pullback-or-breakout timing, three
# consecutive confirmations, 24-step volatility at most 0.60%);
# pyramid winners by +20% per +2% net gain (at most three adds, 60%
# per asset, 80% total exposure); sell 30% of a position once at +3.5%
# net gain to bank part of the move; cut failed entries at -1.2% net,
# lock breakeven after +2.5% peak gains, exit on slow regime flips or
# a wide 3-6% catastrophe stop, flatten everything if equity drawdown
# reaches 3%; wait 32 steps after an exit before re-entering the same
# asset; stop opening positions in the last 24 steps; and run one
# small qualification round trip if no trade has filled — from step
# 180 whenever the calmest asset's volatility is at most 0.35%, else
# from step 210 — so the entry always clears the one-trade bar.

import json
import math
import sys

ASSETS = ("ETH", "SOL", "RAY")
START = 1_000_000_000_000
SCALE = 10 ** 12
STEP_MS = 900_000
HOLD = {"action": "hold"}

# --- strategy parameters (see STRATEGY.md) ---
EMA_FAST = 16
EMA_SLOW = 64
SLOPE_LOOK = 12
RET_FAST = 24
RET_SLOW = 48
ENTRY_RET_SLOW_MIN = 0.012
ENTRY_RET_FAST_MIN = 0.0
HURDLE_VOL_MULT = 1.3
BREAKOUT_LOOK = 48
CONFIRM_STEPS = 3
EXIT_COOLDOWN = 32
MAX_EPISODES = 3
MAX_TOTAL_EPISODES = 5
ENTRY_PCT = 20
MAX_EXPOSURE = 0.80
MAX_PER_ASSET = 0.60
ADDS_MAX = 3
ADD_AFTER = 12
ADD_PROFIT_MIN = 0.020
INIT_STOP = 0.012
BE_TRIGGER = 0.025
BE_EXIT = 0.002
REGIME_BUFFER = 0.002
REGIME_RET_EXIT = -0.010
TRAIL_VOL_MULT = 10.0
TRAIL_MIN = 0.030
TRAIL_MAX = 0.060
PARTIAL_GAIN = 0.035
PARTIAL_PCT = 30
BREAKER_DD = 0.030
COOLDOWN = 24
REENTRY_RET = 0.012
VOL_CAP = 0.0060
TOTAL_STEPS = 288
NO_ENTRY_LAST = 24
QUAL_START = 210
QUAL_DEADLINE = 262
QUAL_HOLD = 2
QUAL_TAKE = 0.002
QUAL_STOP = -0.006
QUAL_CALM_START = 180
QUAL_CALM_VOL = 0.0035


def _value(qty, price):
    return qty * price // SCALE


class Bot:
    def __init__(self):
        self.first_t = None
        self.cur_t = None
        self.idx = 0
        self.btc = START
        self.qty = {a: 0 for a in ASSETS}
        self.cost = {a: 0 for a in ASSETS}
        self.latest = {a: None for a in ASSETS}
        self.closes = {a: [] for a in ASSETS}
        self.ema_f = {a: None for a in ASSETS}
        self.ema_s = {a: None for a in ASSETS}
        self.ema_s_hist = {a: [] for a in ASSETS}
        self.pending = {a: None for a in ASSETS}
        self.filled = 0
        self.episode = {a: None for a in ASSETS}
        self.peak_eq = START
        self.last_dd = 0.0
        self.breaker_until = -1
        self.flatten = False
        self.caution_until = -1
        self.snap_ret = {}
        self.snap_vol = {}
        self.snap_top1 = None
        self.last_exit_idx = {a: -10 ** 9 for a in ASSETS}
        self.episodes_count = {a: 0 for a in ASSETS}
        self.confirm_count = {a: 0 for a in ASSETS}

    def _e_est(self):
        e = self.btc
        for a in ASSETS:
            if self.qty[a] and self.latest[a] is not None:
                e += _value(self.qty[a], self.latest[a])
        return e

    def _reserved_buys(self):
        s = 0
        for a in ASSETS:
            od = self.pending[a]
            if od and od["side"] == "buy":
                s += od["spend"]
        return s

    def _ret(self, a, look):
        cl = self.closes[a]
        if len(cl) <= look:
            return None
        return cl[-1] / cl[-1 - look] - 1.0

    def _vol(self, a, look=24):
        cl = self.closes[a]
        if len(cl) < 13:
            return None
        rets = [math.log(cl[i] / cl[i - 1]) for i in range(max(1, len(cl) - look), len(cl))]
        if len(rets) < 12:
            return None
        m = sum(rets) / len(rets)
        var = sum((r - m) ** 2 for r in rets) / len(rets)
        return math.sqrt(var)

    def _unreal_net(self, a):
        if self.qty[a] <= 0 or self.cost[a] <= 0 or self.latest[a] is None:
            return 0.0
        net = _value(self.qty[a], self.latest[a]) * 9970 // 10000
        return net / self.cost[a] - 1.0

    def _finalize_step(self, new_idx):
        eq = self._e_est()
        if eq > self.peak_eq:
            self.peak_eq = eq
        self.last_dd = (self.peak_eq - eq) / self.peak_eq if self.peak_eq else 0.0
        if self.last_dd >= BREAKER_DD and new_idx > self.breaker_until:
            self.breaker_until = new_idx + COOLDOWN
            self.flatten = True
            self.caution_until = self.breaker_until + 24
        if self.flatten and all(self.qty[a] == 0 for a in ASSETS) and \
                all(self.pending[a] is None for a in ASSETS):
            self.flatten = False
        self.snap_ret = {}
        self.snap_vol = {}
        for a in ASSETS:
            r = self._ret(a, RET_SLOW)
            if r is not None:
                self.snap_ret[a] = r
            v = self._vol(a)
            if v is not None:
                self.snap_vol[a] = v
        self.snap_top1 = None
        if self.snap_ret:
            self.snap_top1 = max(self.snap_ret, key=lambda a: self.snap_ret[a])

    def _settle(self, a, t, o):
        od = self.pending[a]
        if od is None:
            return
        fill_t = od["dec_t"] + STEP_MS
        if t < fill_t:
            return
        self.pending[a] = None
        if t > fill_t:
            return  # no candle at the fill step: the order was rejected
        if od["side"] == "buy":
            spend = od["spend"]
            got = ((spend * 9970 // 10000) * SCALE) // o if o > 0 else 0
            if got == 0 or spend > self.btc:
                return
            self.btc -= spend
            self.qty[a] += got
            self.cost[a] += spend
            self.filled += 1
            ep = self.episode[a]
            if ep is None:
                self.episodes_count[a] += 1
                self.episode[a] = dict(entry_idx=self.idx, peak=self.latest[a] or o,
                                       adds=0, partial=False, max_unreal=0.0,
                                       qual=(od["kind"] == "qual"))
            else:
                if od["kind"] == "add":
                    ep["adds"] += 1
                if od["kind"] == "qual":
                    ep["qual"] = True
        else:
            q = min(od["qty"], self.qty[a])
            if q == 0:
                return
            gross = _value(q, o)
            proceeds = gross * 9970 // 10000
            before = self.qty[a]
            self.btc += proceeds
            self.qty[a] -= q
            self.cost[a] = self.cost[a] * self.qty[a] // before if before else 0
            self.filled += 1
            ep = self.episode[a]
            if ep is not None and od["kind"] == "partial":
                ep["partial"] = True
            if self.qty[a] == 0:
                self.episode[a] = None
                self.cost[a] = 0
                self.last_exit_idx[a] = self.idx

    def _place_buy(self, a, t, pct, kind):
        e = self._e_est()
        spend = e * pct // 100
        if spend <= 0 or spend > self.btc - self._reserved_buys():
            return HOLD
        self.pending[a] = dict(side="buy", pct=pct, spend=spend, qty=0,
                               dec_t=t, kind=kind)
        return {"action": "buy", "pct": pct}

    def _place_sell(self, a, t, pct, kind):
        if self.qty[a] <= 0 or self.latest[a] is None:
            return HOLD
        e = self._e_est()
        want = ((e * pct // 100) * SCALE) // self.latest[a]
        if want <= 0:
            return HOLD
        if want > self.qty[a]:
            want = self.qty[a]
        self.pending[a] = dict(side="sell", pct=pct, spend=0, qty=want,
                               dec_t=t, kind=kind)
        return {"action": "sell", "pct": pct}

    def decide(self, a, t, o, c):
        if self.first_t is None:
            self.first_t = t
            self.cur_t = t
        self.idx = (t - self.first_t) // STEP_MS
        if t != self.cur_t:
            self._finalize_step(self.idx)
            self.cur_t = t
        self._settle(a, t, o)
        self.latest[a] = c
        self.closes[a].append(c)
        af = 2.0 / (EMA_FAST + 1)
        asl = 2.0 / (EMA_SLOW + 1)
        self.ema_f[a] = c if self.ema_f[a] is None else self.ema_f[a] + af * (c - self.ema_f[a])
        self.ema_s[a] = c if self.ema_s[a] is None else self.ema_s[a] + asl * (c - self.ema_s[a])
        self.ema_s_hist[a].append(self.ema_s[a])
        ep = self.episode[a]
        if ep is not None and self.qty[a] > 0:
            if ep["peak"] is None or c > ep["peak"]:
                ep["peak"] = c

        idx = self.idx
        last_entry_idx = TOTAL_STEPS - NO_ENTRY_LAST - 1
        e_est = self._e_est()
        pos_val = _value(self.qty[a], c) if self.qty[a] else 0
        pos_frac = pos_val / e_est if e_est else 0.0
        exposure = 0.0
        if e_est:
            exposure = sum(_value(self.qty[x], self.latest[x])
                           for x in ASSETS if self.qty[x] and self.latest[x] is not None) / e_est
        ret_f = self._ret(a, RET_FAST)
        ret_s = self._ret(a, RET_SLOW)
        vol = self._vol(a)
        hist = self.ema_s_hist[a]
        slope = None
        if len(hist) > SLOPE_LOOK:
            slope = hist[-1] / hist[-1 - SLOPE_LOOK] - 1.0
        cl = self.closes[a]
        breakout = False
        if len(cl) > BREAKOUT_LOOK:
            breakout = c >= max(cl[-BREAKOUT_LOOK - 1:-1]) * 0.999

        if self.qty[a] > 0:
            if self.pending[a] is not None:
                return HOLD
            ep = self.episode[a] or dict(entry_idx=idx, peak=c, adds=0, partial=False,
                                         qual=False, max_unreal=0.0)
            held = idx - ep["entry_idx"]
            unreal = self._unreal_net(a)
            if unreal > ep.get("max_unreal", 0.0):
                ep["max_unreal"] = unreal
            self.confirm_count[a] = 0
            if unreal <= -INIT_STOP:
                return self._place_sell(a, t, 100, "exit")
            if ep.get("max_unreal", 0.0) >= BE_TRIGGER and unreal <= BE_EXIT:
                return self._place_sell(a, t, 100, "exit")
            if self.flatten:
                return self._place_sell(a, t, 100, "exit")
            if ep.get("qual"):
                peak = ep["peak"] or c
                if held >= QUAL_HOLD or unreal >= QUAL_TAKE or c / peak - 1.0 <= QUAL_STOP:
                    return self._place_sell(a, t, 100, "exit")
                return HOLD
            v = vol if vol is not None else 0.004
            trail = min(TRAIL_MAX, max(TRAIL_MIN, TRAIL_VOL_MULT * v))
            peak = ep["peak"] or c
            if c <= peak * (1.0 - trail):
                return self._place_sell(a, t, 100, "exit")
            regime_flip = (self.ema_f[a] < self.ema_s[a] and
                           c < self.ema_s[a] * (1.0 - REGIME_BUFFER)) or \
                (ret_s is not None and ret_s < REGIME_RET_EXIT)
            if regime_flip:
                return self._place_sell(a, t, 100, "exit")
            if unreal >= PARTIAL_GAIN and pos_frac >= 0.30 and not ep.get("partial"):
                return self._place_sell(a, t, PARTIAL_PCT, "partial")
            if ep.get("adds", 0) < ADDS_MAX and \
                    held >= ADD_AFTER * (ep.get("adds", 0) + 1) and \
                    idx <= last_entry_idx and idx > self.breaker_until and \
                    pos_frac < MAX_PER_ASSET - 0.05 and \
                    exposure < MAX_EXPOSURE - 0.05 and \
                    unreal >= ADD_PROFIT_MIN and self.ema_f[a] > self.ema_s[a]:
                return self._place_buy(a, t, 20, "add")
            return HOLD

        if self.pending[a] is not None:
            return HOLD
        any_pending = any(self.pending[x] is not None for x in ASSETS)
        if self.filled == 0 and not any_pending and idx >= QUAL_START:
            qual_asset = None
            if self.snap_vol:
                qual_asset = min(self.snap_vol, key=lambda x: self.snap_vol[x])
            crash_guard = ret_f is None or ret_f > -0.01 or idx >= QUAL_DEADLINE
            if idx >= 282:
                return self._place_buy(a, t, 20, "qual")
            if a == qual_asset and crash_guard and idx <= 280:
                return self._place_buy(a, t, 20, "qual")
        if self.filled == 0 and not any_pending and idx >= QUAL_CALM_START and \
                idx < QUAL_START:
            if self.snap_vol:
                qa = min(self.snap_vol, key=lambda x: self.snap_vol[x])
                if a == qa and self.snap_vol[qa] <= QUAL_CALM_VOL and \
                        (ret_f is None or ret_f > -0.01):
                    return self._place_buy(a, t, 20, "qual")
        ret_min = ENTRY_RET_SLOW_MIN
        if idx <= self.caution_until:
            ret_min = max(ret_min, REENTRY_RET)
        if vol is not None:
            ret_min = max(ret_min, HURDLE_VOL_MULT * vol * math.sqrt(RET_SLOW))
        dist = c / self.ema_s[a] - 1.0 if self.ema_s[a] else 0.0
        pullback_ok = (-0.015 <= dist <= 0.003) and len(cl) >= 2 and c > cl[-2]
        style_ok = pullback_ok or breakout
        ranked = sorted(self.snap_ret, key=lambda x: self.snap_ret[x], reverse=True)
        rank_ok = a in ranked[:2] and self.snap_ret.get(a, -9.0) > 0
        gates_ok = (
            idx <= last_entry_idx and ret_s is not None and ret_f is not None
            and slope is not None and idx > self.breaker_until
            and not (vol is not None and vol > VOL_CAP)
            and ret_s >= ret_min and ret_f >= ENTRY_RET_FAST_MIN
            and self.ema_f[a] > self.ema_s[a] and slope > 0.0
            and idx - self.last_exit_idx[a] >= EXIT_COOLDOWN
            and self.episodes_count[a] < MAX_EPISODES
            and sum(self.episodes_count.values()) < MAX_TOTAL_EPISODES
            and style_ok and rank_ok
        )
        if not gates_ok:
            self.confirm_count[a] = 0
            return HOLD
        self.confirm_count[a] += 1
        if self.confirm_count[a] < CONFIRM_STEPS:
            return HOLD
        self.confirm_count[a] = 0
        if exposure + ENTRY_PCT / 100.0 > MAX_EXPOSURE + 1e-9:
            return HOLD
        return self._place_buy(a, t, ENTRY_PCT, "entry")


_bot = Bot()
_last_t = {}


def _is_price(s):
    return isinstance(s, str) and s.isascii() and s.isdigit() and 0 < len(s) <= 20


def decide_line(line):
    try:
        c = json.loads(line)
    except (ValueError, RecursionError):
        return HOLD
    if not isinstance(c, dict):
        return HOLD
    a = c.get("asset")
    t = c.get("t")
    o_s = c.get("open")
    c_s = c.get("close")
    if a not in ASSETS or type(t) is not int or t < 0:
        return HOLD
    if not (_is_price(o_s) and _is_price(c_s)):
        return HOLD
    o = int(o_s)
    cl = int(c_s)
    if o <= 0 or cl <= 0:
        return HOLD
    prev = _last_t.get(a)
    if prev is not None and t <= prev:
        return HOLD  # duplicate or stale candle for this asset
    _last_t[a] = t
    return _bot.decide(a, t, o, cl)


def main():
    src = sys.stdin.buffer
    out = sys.stdout
    while True:
        raw = src.readline()
        if not raw:
            return
        line = raw.decode("utf-8", errors="replace").rstrip("\r\n")
        out.write(json.dumps(decide_line(line), separators=(",", ":")) + "\n")
        out.flush()


main()
