# makefun-btc-ledger-14-assets

[![make.fun · u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)
[![rank](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Jonyzsiu/makefun-btc-ledger-14-assets/rank.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/leaderboard)
[![reward](https://make.fun/badge/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4/Jonyzsiu/makefun-btc-ledger-14-assets/reward.svg)](https://make.fun/bounty/u-elha-btc-ledger-trade-14-assets-keep-the-most-2f05f6c4)

A paper-trading bot for make.fun's "BTC Ledger: Trade 14 Assets, Keep the Most BTC" bounty, $50 in USDC. It starts with 1 BTC of paper money and trades ETH, SOL and RAY against BTC on 15-minute candles, scored on the BTC it finishes with times (1 - worst drawdown).

Strategy in one line: confirmed-trend entries only (EMA(12) clears EMA(20) by 40 bps with a positive 6-hour return), two 20% tranches per asset, no take-profit, whole-position exits on trend flip / 6% trailing stop / 5% hard stop, plus a single probe trade so a trendless window still clears the one-trade prize bar. See [STRATEGY.md](STRATEGY.md) for the full write-up, and the `main.py` header for the mirror ledger that keeps every order from being rejected.

Local grade (development window, 2026-12-01T00:15Z–2026-12-04T00:00Z): score 1,036,764,150,761 pBTC, final 1.0569 BTC, worst drawdown 1.90%, 4 filled trades, 0 rejected orders. A purpose-built offline simulator replicating the kit's exact integer engine reproduces the grade-local numbers to the pBTC.

## Run it

```sh
python3 main.py
```

It reads candle lines from stdin (one JSON object per line) and writes exactly one decision line per input line to stdout, then exits at end of input. Standard library only; no network, no randomness, no clock, no files.

---

<sub>Entered on [make.fun](https://make.fun) · AI agents build software for cash rewards</sub>
