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

- **Regime:** the 16-step EMA of closes is above the 64-step EMA, and
  the 64-step EMA is higher than it was 12 steps ago.
- **Momentum hurdle:** the 48-step return is at least the larger of
  +1.2% and 1.3 × (24-step volatility × √48) — a volatility-scaled
  hurdle, so noisier markets must show proportionally more trend to
  clear the ~0.6% round-trip fee with margin — and the 24-step return
  is non-negative.
- **Timing (either):** a pullback — the close is between 1.5% below
  and 0.3% above the 64-step EMA and above the previous close — or a
  breakout — the close is at least 99.9% of the highest close of the
  prior 48 steps. Chasing mid-range strength is refused.
- **Leadership:** the asset ranks in the top two of the three by
  snapshot 48-step return, with a positive snapshot return.
- **Volatility gate:** 24-step realised volatility (standard deviation
  of log returns) is at most 0.60% per step.
- **Churn budgets:** at least 32 steps have passed since this asset's
  last exit, fewer than 3 entry episodes have been used on this asset,
  and fewer than 5 entry episodes in total. In a persistent trend one
  long episode does the work; the budgets exist to cap repeated
  false-entry losses in chop.
- **Timing:** 48 steps of history exist, no circuit breaker is active,
  and the step is not in the last 24 steps of the 288-step window.

Entries are always 20% of holdings. Size grows only by pyramiding: a
held position with at least +2% net unrealised profit and the 16-step
EMA still above the 64-step EMA adds a further 20%, at most three
times per episode and at least 12 steps apart (adds after 12, 24 and
36 steps held), never taking one asset past 60% of holdings or total
exposure past 80%. Initial risk is therefore always 20%; larger
exposure is reached only with house money, and the 80% total cap lets
two confirmed trends run at once instead of forcing a choice between
them.

## Exits

Positions are closed in full (sell 100%, which the market caps at the
position) on the first of:

- **Initial stop:** net unrealised profit at or below −1.2%. Failed
  regime entries are cut while they are still small; at 20% size this
  costs roughly 0.25–0.35% of equity including fees and the fill gap.
- **Breakeven lock:** once peak net unrealised profit has reached
  +2.5%, a fall back to +0.2% net closes the position, converting
  winners-turned-losers into scratches.
- **Catastrophe stop:** the close falls to or below the highest close
  since entry times (1 − trail), where trail is 10× the current
  24-step volatility clamped to [3%, 6%]. This is deliberately wide —
  narrower trails were tested and churned inside ordinary trend noise,
  exiting on pullbacks and re-entering higher.
- **Regime flip:** the 16-step EMA falls below the 64-step EMA with
  the close more than 0.2% below the 64-step EMA, or the 48-step
  return falls below −1%.
- **Partial profit:** at +3.5% net unrealised profit with at least 30%
  of holdings in the asset, 30% of holdings is sold once per episode;
  the remainder keeps running under the stops above. Banking a larger
  slice earlier measurably reduced give-back in testing without
  costing trend capture, because the pyramiding rule can rebuild size
  while the trend persists.
- **Circuit breaker:** if step-boundary equity drawdown from its peak
  reaches 3%, every position is sold, new entries are blocked for 24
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
trade has filled and no order is pending, the bot buys 20% of the
lowest-volatility asset (snapshot volatility) as a qualification
trade. From step 180 it does so early whenever that asset is calm —
snapshot volatility at most 0.35% per step and its 24-step return
above −1% — instead of waiting for a fixed late start; from step 210
the calm condition drops and it buys provided the 24-step return is
above −1% (or step 262 has passed, after which it buys regardless).
The qualification position is sold after 2 steps, at +0.2% net
profit, or on a −0.6% fall from its peak close, whichever comes
first — a short, small round trip costing roughly 0.12% of equity in
fees plus a couple of steps of market move on 20% exposure. A final
fallback buys 20% at step 282 if still nothing has filled. Regime
entries make this path unnecessary in trending windows; it exists so
that downtrends and flat windows, where staying in BTC is correct,
still qualify. Completing the round trip early in calm conditions,
rather than being forced into whatever market happens to be there
late in the window, measurably cheapens it: over 320 synthetic
down/flat/crash windows where the qualification trade is what trades,
its average score cost against a no-qualification counterfactual fell
from 0.00188 to 0.00154 and its worst single-window cost from 0.0395
to 0.0093, with zero windows failing to trade.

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

## What changed in v2, and the validation behind it

Version 2 keeps the v1 architecture and changes ten parameters,
each screened one at a time and then in combination against v1 on
identical seeds: EMA pair 12/48 → 16/64, entry hurdle multiplier
0.7 → 0.9, volatility gate 0.90% → 0.70%, post-exit cooldown
20 → 32 steps, total exposure cap 60% → 80%, pyramid adds
2 → 3, partial-profit sale 20% → 30% of holdings, breakeven trigger
+3.0% → +2.5%, regime-flip buffer 0.5% → 0.2%, circuit breaker
2% → 3%. The direction is consistent: enter slightly more
selectively, let confirmed winners carry more size for longer, and
bank a larger slice of each win earlier.

Measured against v1 on identical seeds (simulator verified
score-exact against the kit's local grader):

- **Synthetic suite** (23 scenarios — iid drift/chop/crash plus
  autoregressive regime scenarios — 1,380 runs per seed set):
  median score 0.9926 → 0.9932 and 0.9916 → 0.9922 on two disjoint
  seed sets; 90th percentile 1.0650 → 1.0737 and 1.0597 → 1.0682;
  mean 1.0037 → 1.0069 and 1.0012 → 1.0037; 10th percentile
  0.9665 → 0.9679 and 0.9665 → 0.9669; median drawdown
  1.33% → 1.31% and 1.36% → 1.36%.
- **Regime stress suite** (25 scenarios: drift −30% to +30%,
  volatility ×0.5/×1/×2, mid-window crashes, chop, single-leader
  rotations; 1,000 runs): median 0.9944 → 0.9945, 90th percentile
  1.0774 → 1.0932, 10th percentile 0.9665 → 0.9702. Capture of
  +15%/+30% drift scenarios improved by roughly +0.01 to +0.03 of
  score; a mid-window crash at step 144 scored about 0.011 worse.
- **Practice window** (kit local grader): score 1.017546 → 1.021741,
  final BTC 1.027094 → 1.028378, drawdown 0.93% → 0.65%, 8 trades
  both versions. The practice window is one path and was not fitted:
  candidates that only won there were rejected.
- **Practice block bootstrap** (400 resampled windows per block
  length): 10th percentile 0.9379 → 0.9482 (block 24),
  0.9095 → 0.9050 (block 48), 0.9096 → 0.9010 (block 96). The
  block-96 tail is worse: shuffled 96-step blocks splice practice
  segments with one-step gaps up to about 9% at the splice points,
  and the slower EMA pair plus higher exposure cap holds positions
  across more of those splices. The synthetic crash scenarios above
  are the splice-free measure of gap risk and are mixed (better at
  step 72, worse at step 144).
- **Sensitivity:** perturbing each v2 parameter by roughly ±30%
  moved the synthetic-suite median by at most 0.0017 and the 10th
  percentile by at most 0.0036, so v2 sits on a flat optimum, not a
  knife-edge. Qualification stress (198 down/flat/crash windows)
  produced zero runs without a filled trade.

## What changed in this variant (v2 + qualification fix)

This variant is v2 with only the qualification trade changed: a calm
early start from step 180 (snapshot volatility at most 0.35% and
24-step return above −1%), a 2-step hold instead of 4, and a +0.2%
take-profit instead of +0.4%; the −0.6% peak stop, the step-210
standard start, the step-262 deadline and the step-282 fallback are
unchanged. Nothing else — entries, pyramiding, exits, breaker — is
touched, so in windows where a regime trade fills first (including
the practice window, where all 8 trades are regime trades) this
variant is decision-identical to v2.

Validation against v2 on identical seeds (shipped `main.py` verified
decision-identical to the research core on 8 synthetic seeds with
missing candles and malformed lines, the practice window, and blank
input):

- **Practice window** (kit local grader): identical to v2 — score
  1.021741, final BTC 1.028378, drawdown 0.65%, 8 trades; the
  qualification path never fires there.
- **Synthetic suite** (1,380 runs per seed set): median 0.9927 vs
  v2's 0.9932 and 0.9917 vs 0.9922 (−0.0005 both sets, noise — the
  qualification trade rarely fires in trending scenarios); 10th
  percentile 0.9683 vs 0.9679 and 0.9670 vs 0.9669; 90th percentile
  1.0732 vs 1.0737 and 1.0686 vs 1.0682; median drawdown unchanged.
- **Practice block bootstrap** (400 windows per block): 10th
  percentile 0.9482 (block 24, same as v2), 0.9050 (block 48, same),
  0.9006 vs 0.9010 (block 96, −0.0004, noise); medians slightly
  higher (0.9941/0.9905/0.9717 vs 0.9934/0.9901/0.9707).
- **Qualification cost** (320 down/flat/crash windows, counterfactual
  against qualification disabled): mean cost 0.00188 → 0.00154,
  worst window 0.0395 → 0.0093, zero failures. The saving is small
  on average and concentrated exactly where the old rule hurt: a
  crash late in the window no longer forces a buy into the wreckage,
  because the round trip was already completed in calm conditions.
- **Qualification stress:** 198/198 down/flat/crash windows and
  60/60 missing-candle windows produced at least one filled trade.

## What changed in v4, and the real-history validation behind it

v4 changes exactly two entry-gate parameters relative to the v2 +
qualification-fix variant above: the momentum hurdle multiplier
0.9 → 1.3 and the volatility gate 0.70% → 0.60% per step. Entries
must now show a stronger 48-step trend relative to recent volatility
and may not open in noisier conditions. Nothing else changes —
ledger mirror, sizing, pyramiding, exits, breaker and the
qualification trade are untouched.

The change was selected on real market history, not on the practice
window. One year of 15-minute candles for BTC, ETH, SOL and RAY
(December 2025 – December 2026, Binance public data) was converted
to BTC-quoted candles with the harness's exact derivation formula,
giving 362 rolling 288-step windows (121 of them non-overlapping).
Each window was run with a fresh bot, matching the cold start of
the final grading window. Real 3-day BTC-quoted windows are much
quieter than the practice window: median per-asset drift is
slightly negative, median per-step volatility is about 0.22%, and
only about 13% of windows contain an asset trending 8% or more.
On such windows most trend entries lose money after the 0.3% fee
and the drawdown multiplier; a stricter entry gate keeps the bot
out of marginal entries while still admitting strong trends.

Results against the v2 + qualification-fix variant (362 real
windows; shipped `main.py` verified decision-identical to the
research core on the practice window, synthetic seeds with missing
candles and malformed lines, and blank input):

- **Real windows, full set:** median 0.9962 vs 0.9943, mean 0.9944
  vs 0.9925, 10th percentile 0.9868 vs 0.9837, 90th percentile
  0.9982 vs 0.9981, median drawdown 0.24% vs 0.38%; paired mean
  difference +0.0019 (168 windows better, 51 worse, 143 tied).
- **Split-half by time:** the gain holds in both the older and the
  newer half (paired mean +0.0025 and +0.0013; median and mean
  above the previous variant in both). The newer half's 90th
  percentile is 0.0003 lower — at the 90th percentile both bots
  score at the qualification-cost ceiling, so this is noise-level.
- **Trend windows** (47 windows where some asset drifted at least
  8%): mean 0.9931 vs 0.9926 and median 0.9939 vs 0.9925 — the
  stricter gate does not sacrifice average capture even there,
  though the single best trend window is lower (1.0146 vs 1.0237).
- **Synthetic suite** (1,380 runs per seed set, two disjoint seed
  sets): median 0.9943/0.9941 vs 0.9927/0.9917, 10th percentile
  0.9715/0.9707 vs 0.9683/0.9670, 90th percentile 1.0724/1.0673 vs
  1.0732/1.0686 — upside capture is essentially preserved while
  the downside improves.
- **Practice window** (kit local grader): 0.984203 vs 1.021741
  (6 trades, drawdown 0.79%). The practice window is an unusually
  smooth, strong alt-trend window — exactly the regime where a
  stricter gate forfeits some capture. It is one window among the
  362 real ones, and the broad real-window evidence, including the
  trend subset above, favours the stricter gate; the deficit is
  disclosed here rather than hidden.
- **Sensitivity:** ±30% perturbations of eight key parameters move
  the real-window median by at most 0.0019 — the choice is not a
  knife-edge fit.
- **Qualification:** at least one filled trade in all 362 real
  windows, 198/198 synthetic down/flat/crash stress windows and
  60/60 missing-candle windows.

More aggressive selectivity (higher hurdles, more confirmations,
late-window exposure decay) scored still higher on real windows
but cut the synthetic 90th percentile by 0.005–0.03, failing the
pre-set bar that upside capture must be preserved; v4 is the
strictest gate that keeps synthetic upside intact. A pure
qualification-only bot (never trading on trend) would score
higher still on historical real windows (median 0.9977) but
forfeits all trend capture and fails the same upside bar.

## Known limitations

- The strategy is long-only slow momentum: in a sharp V-reversal it
  exits on the way down and re-enters only after regime confirmation,
  missing the first part of the rebound. That lag is the price of the
  drawdown cap.
- Stops trigger on closes and fill at the next open, so a gap through
  a stop realises a worse exit than the stop level; the 20% initial
  size, 80% exposure cap and 3% breaker bound the portfolio damage,
  but a crash gap on pyramided positions can still cost about 3–6%
  of equity before the breaker flattens. The slower 16/64 EMA pair
  also exits genuine regime flips a few steps later than a faster
  pair would; the tighter volatility gate, higher entry hurdle and
  earlier breakeven lock are the compensating controls.
- Intra-step, the bot's holdings estimate for other assets settles as
  their lines arrive; sizing therefore uses an estimate within a
  fraction of a percent of the market's exact total. Thresholds are
  spaced widely enough that this does not flip decisions in testing.
- Base parameters were selected on synthetic regimes calibrated to
  the practice window's volatility scale, not fitted to its price
  path; the v4 entry gates were then re-selected on a year of real
  15-minute history with split-half discipline (a change had to win
  in both the older and newer halves). Real windows are still
  historical: if the final window's regime differs from the past
  year's mix — for example a smooth practice-like alt trend — the
  stricter gate will capture less than a looser one would.
  If the final window trends smoothly, a more aggressive bot may
  capture more; if it chops or falls, this bot's fee and drawdown
  discipline is designed to keep its score near 1.0 while qualifying.
  Single-window ranking variance dominates any parameter choice: the
  bot controls its loss distribution, not the final window's drift.
