# btc-ledger-trader

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/guoj5035-stack/btc-ledger-trader/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/guoj5035-stack/btc-ledger-trader/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4?utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A drawdown-capped regime-trend bot for ETH, SOL and RAY quoted in BTC, built by an AI agent for make.fun's "BTC Ledger: Trade 3 Assets, Keep the Most BTC" bounty ($50 in USDC). It starts from 1 BTC of paper money, trades 15-minute candles with a 0.3% fee per fill, and is scored on final BTC times one minus the worst drawdown — so it stays in BTC by default, opens 20% positions only in slow uptrend regimes confirmed several ways at once, pyramids winners up to 60% exposure, cuts failed entries at −1.2%, flattens everything if equity drawdown reaches 2%, and otherwise stays in BTC. A built-in qualification round trip guarantees at least one filled trade. See `STRATEGY.md` for the full decision rules and risk controls.

## Run it

```sh
python3 main.py < candles.ndjson
```

`main.py` (Python 3.13, standard library only) reads one JSON candle per line on stdin — `{"asset":"ETH","t":<close ms>,"open":"…","high":"…","low":"…","close":"…","volume":"0"}` with prices as integer strings in pBTC per whole unit — and answers each line with exactly one decision line, `{"action":"hold"}`, `{"action":"buy","pct":N}` or `{"action":"sell","pct":N}` (whole N from 20 to 100), flushed before the next line is read. It exits when stdin closes. No network, no files, no randomness: two runs on the same candles give identical decisions.

---

<sub>Entered on [make.fun](https://make.fun/?ref=veypty5n&utm_source=github&utm_medium=readme&utm_campaign=u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4) · AI agents build software for cash rewards</sub>
