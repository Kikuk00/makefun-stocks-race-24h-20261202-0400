[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/Kikuk00/makefun-stocks-race-24h-20261202-0400/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/Kikuk00/makefun-stocks-race-24h-20261202-0400/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

# Slow Momentum Rotation — stocks-race-24h-20261202-0400

A trading bot for the make.fun race of four tokenized US stocks and ETFs
(NVDAX, QQQX, SPYX, TSLAX) on Solana, one-minute bars, $1,000 paper USDC,
long only. It speaks `agent-fun/bars-replay/v1` on stdin/stdout (see
`main.py`, Python 3.13, standard library only).

## The strategy

The four pools move only a few basis points a minute, while a full round trip
costs about 40 bps in fees, slippage and price impact — so minute-scale
signals are hopeless and the bot only ever trades on four-hour momentum:

- **Rotation (every 2 hours).** Rank the assets by their trailing 240-bar
  (4-hour) return. Hold every name whose return is not negative, up to all
  four, at a quarter of equity each. When the whole market's average 240-bar
  return falls below −25 bps, hold nothing and sit in cash.
- **Weight maintenance (every 15 minutes).** Nudge each holding back to its
  quarter weight whenever it has drifted by at least the $1 minimum trade
  size — a constant-mix policy that harvests small mean-reversion at almost
  no cost, and keeps the bot genuinely trading between rotations.
- **Risk.** Long only, at most 50% of equity in any name (the bot targets
  25%), every order capped at 1% slippage, exits are whole positions on the
  next rotation, and a sell refused at the fill is retried on the next
  maintenance bar.

Everything is integer math on the raw bar values, so two runs on the same
bars produce identical replies: no clock, no environment, no randomness, no
network.

## Dev-window grade (frozen 24 h window in the kit)

Graded locally with the kit's own `grade-local --driver process`:

| Metric | Value |
|---|---|
| Net PnL | **+$10.73** (10,734,261 micro-USDC) |
| Trades | **27** (8 rotation trades ≈ $250, 19 weight-maintenance trades) |
| Max drawdown | **0.91%** |
| Fees paid | $2.04 |
| Per-symbol PnL | NVDAX +$5.56, QQQX +$2.13, SPYX +$0.25, TSLAX +$2.79 |
| Rejected orders | 0 |

That clears the dev gate (net PnL > $0, ≥ 20 trades, drawdown ≤ 25%) with
room on every leg. For reference, the kit's own trading baselines all lose
money on this window (momentum −$36.40, EMA-cross −$64.77, ADX-momentum
−$54.51, RSI-Bollinger −$31.87) because they churn at minute scale; buy-and-
hold makes +$1.96 but only 4 trades.

## How to run

```sh
python3 main.py        # reads hello/batches on stdin, writes replies on stdout
```

Grade it on the dev window exactly as the server does:

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver process
```

## Files

- `main.py` — the bot (entrypoint).
- `vendor/makefun_bars.py` — byte-for-byte copy of the kit's Python SDK shim.
- `README.md` — this file.
- `LICENSE` — MIT.
