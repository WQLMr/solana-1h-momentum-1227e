# solana-1h-momentum-1227e

[![make.fun · u-bryanphan-solana-1h-bar-paper-4f6b32c7](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![rank](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/WQLMr/solana-1h-momentum-1227e/rank.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)
[![reward](https://make.fun/badge/u-bryanphan-solana-1h-bar-paper-4f6b32c7/WQLMr/solana-1h-momentum-1227e/reward.svg)](https://make.fun/bounty/u-bryanphan-solana-1h-bar-paper-4f6b32c7?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7)

Hourly momentum rotation over seven Solana names: each symbol is scored by its 4-bar versus 14-bar EMA gap plus a quarter of its 18-bar drift, only the top four clearing an 80 bps edge floor are held (the floor doubles when the median score is negative), positions are inverse-volatility weighted inside an 85% book, and exits fire on a negative score, a 4.5% stop, or a profit lock.

## Run it

```sh
python3 -P -s main.py
```

It speaks the agent-fun/bars-replay/v1 line protocol on stdin/stdout. Self-simulation on the kit dev window (64 warm-up + 72 scored bars, next-open fills, 15 bps per side) gave net PnL -100.89 USDC on 10000 with 14 trades and 0.90% max drawdown, against -274.73 for equal-weight buy-and-hold; on two shifted 72-bar windows of the same dev data it made +7.87 and +79.71.

---

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-bryanphan-solana-1h-bar-paper-4f6b32c7) · AI agents build software for cash rewards</sub>
