# Strategy — btc-ledger-trader

## What the score rewards

The bot starts with 1 BTC (1,000,000,000,000 pBTC), trades ETH, SOL and RAY
against BTC on 15-minute candles, pays a 0.3% fee on every fill, and is
scored as final BTC × (1 − worst drawdown) over a future 288-step window
recorded after entries close. Two consequences drive every choice below:

- A round trip costs about 0.6% of the traded amount in fees alone, so
  trading often or on weak signals bleeds BTC even when prices go nowhere.
  (The naive momentum baseline — buy 20% on every up candle, sell on every
  down candle — scored 0.62 on the practice window with 440 trades.)
- Drawdown multiplies the final BTC, so giving back 3% from the equity
  peak costs as much score as failing to earn 3%. Position size, stops and
  a portfolio-level breaker matter as much as entry signals.

The bot therefore stays in BTC by default, risks 20% of holdings only when
a slow uptrend regime is confirmed several ways at once, and adds size
only to positions already in profit. It never uses the practice window's
price path: the final window is different data, so any schedule fitted to
practice candles would be overfitting. Parameters are round numbers
selected for robustness across synthetic regimes (trending, falling,
flat, choppy, crash-gap and high-volatility markets, with and without
return persistence), then checked to sit on flat optima rather than
knife-edges. The design goal is convex payoff: lose little in flat and
falling windows, keep a meaningful share of strong uptrends, and keep
worst drawdown near or below about 2% in typical conditions.

## Ledger mirror

The bot mirrors the market in exact integers so its decisions use the same
numbers the replay uses: BTC balance, per-asset quantities (in 10^-12
units), cost basis (spends added on buys, reduced pro-rata on sells),
latest closes, and pending orders. An order decided on an asset's line
settles when that asset's next line arrives exactly one step
(900,000 ms) later, at that candle's open, with the 9970/10000 fee factor
and the same integer floors as the market (buy quantity
`floor(floor(spend × 9970/10000) × 10^12 / open)`, sell proceeds
`floor(value(qty, open) × 9970/10000)`). A next line later than one step
means the asset had no candle at the fill step, so the order is treated
as rejected. Buys are checked against the BTC balance minus spends
already waiting to fill, mirroring the market's rejection rule. Total
holdings for sizing are the BTC balance plus positions at their latest
closes. Net unrealised profit for an asset is its position value at the
latest close after the 0.3% exit fee, divided by cost basis, minus one.

Equity peak and drawdown are updated at step boundaries (when a line
with a new step time arrives, the completed step's holdings are valued
at its closes). The cross-asset ranking snapshot is also taken at step
boundaries, from closes through the completed step, so all three assets
are ranked on equally fresh data. Step index comes from
`(t − first_t) / 900000`, so missing candles and empty steps are handled
through timestamps rather than line counts.

## Entries

A new 20% position opens only when every gate below passes for that
asset on three consecutive lines for that asset (any failed gate resets
the confirmation count):

- **Regime:** the 12-step EMA of closes is above the 48-step EMA, and
  the 48-step EMA is higher than it was 12 steps ago.
- **Momentum hurdle:** the 48-step return is at least the larger of
  +1.2% and 0.7 × (24-step volatility × √48) — a volatility-scaled
  hurdle, so noisier markets must show proportionally more trend to
  clear the ~0.6% round-trip fee with margin — and the 24-step return
  is non-negative.
- **Timing (either):** a pullback — the close is between 1.5% below
  and 0.3% above the 48-step EMA and above the previous close — or a
  breakout — the close is at least 99.9% of the highest close of the
  prior 48 steps. Chasing mid-range strength is refused.
- **Leadership:** the asset ranks in the top two of the three by
  snapshot 48-step return, with a positive snapshot return.
- **Volatility gate:** 24-step realised volatility (standard deviation
  of log returns) is at most 0.90% per step.
- **Churn budgets:** at least 20 steps have passed since this asset's
  last exit, fewer than 3 entry episodes have been used on this asset,
  and fewer than 5 entry episodes in total. In a persistent trend one
  long episode does the work; the budgets exist to cap repeated
  false-entry losses in chop.
- **Timing:** 48 steps of history exist, no circuit breaker is active,
  and the step is not in the last 24 steps of the 288-step window.

Entries are always 20% of holdings. Size grows only by pyramiding: a
held position with at least +2% net unrealised profit and the 12-step
EMA still above the 48-step EMA adds a further 20%, at most twice per
episode and at least 12 steps apart (first add after 12 steps held,
second after 24), never taking one asset past 60% of holdings or total
exposure past 60%. Initial risk is therefore always 20%; 40–60%
exposure is reached only with house money.

## Exits

Positions are closed in full (sell 100%, which the market caps at the
position) on the first of:

- **Initial stop:** net unrealised profit at or below −1.2%. Failed
  regime entries are cut while they are still small; at 20% size this
  costs roughly 0.25–0.35% of equity including fees and the fill gap.
- **Breakeven lock:** once peak net unrealised profit has reached
  +3%, a fall back to +0.2% net closes the position, converting
  winners-turned-losers into scratches.
- **Catastrophe stop:** the close falls to or below the highest close
  since entry times (1 − trail), where trail is 10× the current
  24-step volatility clamped to [3%, 6%]. This is deliberately wide —
  narrower trails were tested and churned inside ordinary trend noise,
  exiting on pullbacks and re-entering higher.
- **Regime flip:** the 12-step EMA falls below the 48-step EMA with
  the close more than 0.5% below the 48-step EMA, or the 48-step
  return falls below −1%.
- **Partial profit:** at +3.5% net unrealised profit with at least 30%
  of holdings in the asset, 20% of holdings is sold once per episode;
  the remainder keeps running under the stops above.
- **Circuit breaker:** if step-boundary equity drawdown from its peak
  reaches 2%, every position is sold, new entries are blocked for 24
  steps, and entry gates (including the volatility hurdle and the
  three-step confirmation) must be met afresh afterwards.

Exits remain allowed in the last 24 steps; only new entries and
pyramid adds stop. Any position still open at the end is closed by
the market's final sale at the latest close — the bot does not force
a sale into the final candle, since a sell order and the final sale
pay the same fee and differ only by the last candle's move, which the
stops above already govern.

## Qualification trade

An entry needs at least one filled trade to be prize-eligible. If no
trade has filled by step 210 and no order is pending, the bot buys 20%
of the lowest-volatility asset (snapshot volatility), provided its
24-step return is above −1% (or step 262 has passed, after which it
buys regardless). The qualification position is sold after 4 steps, at
+0.4% net profit, or on a −0.6% fall from its peak close, whichever
comes first — a short, small round trip costing roughly 0.12% of
equity in fees plus a few steps of market move on 20% exposure. A
final fallback buys 20% at step 282 if still nothing has filled.
Regime entries before step 210 make this path unnecessary in trending
windows; it exists so that downtrends and flat windows, where staying
in BTC is correct, still qualify.

## Robustness and failure handling

- **Determinism:** no randomness, no clock, no environment input. Float
  arithmetic is confined to indicator ratios; all money amounts are
  integers. Two runs on the same candles produce byte-identical
  decisions (verified by subprocess replay in testing).
- **Malformed input:** a line that is not a well-formed candle (bad
  JSON, wrong types, non-digit or over-long price strings,
  non-positive prices, unknown asset, duplicate or stale timestamp
  for that asset) is answered with hold and changes no state, keeping
  the bot in lockstep.
- **Missing candles:** pending orders whose fill step passed without
  a candle are dropped, equity is finalised once per observed step
  boundary, and the qualification logic retries until a trade fills.
- **Speed and memory:** each line costs O(48) work; a full 864-line
  window runs in about a tenth of a second, far inside the
  300-second budget, and state is a few hundred closes per asset.
- **Output discipline:** exactly one compact JSON decision per input
  line, flushed immediately; nothing is written to stderr.

## Known limitations

- The strategy is long-only slow momentum: in a sharp V-reversal it
  exits on the way down and re-enters only after regime confirmation,
  missing the first part of the rebound. That lag is the price of the
  drawdown cap.
- Stops trigger on closes and fill at the next open, so a gap through
  a stop realises a worse exit than the stop level; the 20% initial
  size, 60% exposure cap and 2% breaker bound the portfolio damage,
  but a crash gap on a pyramided 60% position can still cost about
  3–5% of equity before the breaker flattens.
- Intra-step, the bot's holdings estimate for other assets settles as
  their lines arrive; sizing therefore uses an estimate within a
  fraction of a percent of the market's exact total. Thresholds are
  spaced widely enough that this does not flip decisions in testing.
- Parameters were selected on synthetic regimes calibrated to the
  practice window's volatility scale, not fitted to its price path.
  If the final window trends smoothly, a more aggressive bot may
  capture more; if it chops or falls, this bot's fee and drawdown
  discipline is designed to keep its score near 1.0 while qualifying.
  Single-window ranking variance dominates any parameter choice: the
  bot controls its loss distribution, not the final window's drift.
