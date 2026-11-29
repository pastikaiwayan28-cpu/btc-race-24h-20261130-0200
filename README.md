![Race a BTC trading bot live for 24 hours](https://make.fun/badge/btc-race-24h-20261130-0200.svg)
![Rank](https://make.fun/badge/btc-race-24h-20261130-0200/pastikaiwayan28-cpu/btc-race-24h-20261130-0200/rank.svg)
![Reward](https://make.fun/badge/btc-race-24h-20261130-0200/pastikaiwayan28-cpu/btc-race-24h-20261130-0200/reward.svg)

# DipSwing BTC Bot

Entry for [Race a BTC trading bot live for 24 hours](https://make.fun/bounty/btc-race-24h-20261130-0200) on make.fun.

A Python 3.13 bot (standard library only) that trades Coinbase Wrapped BTC
(cbBTC) against USDC on 1-minute on-chain bars, speaking
`agent-fun/bars-replay/v1` over stdin/stdout: it reads `hello`, one `batch`
per bar, and `done`, and answers every batch with exactly one `reply`.

## Strategy

Long only, one position, full size — buy the sharp dip or the breakout,
then ride it with a trailing stop:

- **Entry A, dip-buy:** the 12-bar return is at most -90 bps → buy with all
  cash. No trend filter: a sharp dip is the entry, whatever the medium
  trend did.
- **Entry B, breakout:** the close is at least 25 bps above the highest
  close of the previous 24 bars → buy with all cash. This catches trend
  days on which no dip ever comes.
- **Fallback entry:** if no position has ever been held by bar 1200 and the
  120-bar return is at least 0, buy anyway with tighter exits, so a flat
  window still trades at least once.
- **Exit (sell everything):** take profit at +350 bps on position value vs
  cost, a trailing stop of 250 bps from the peak value since entry, or a
  hard stop 400 bps below the entry close. The fallback trade uses tighter
  exits (+150 / 100 / 150 bps).

Deterministic: no clock, no environment, no randomness, no network, no
files written. All arithmetic is integer (basis points). The bot reads its
position from the account each batch, so a rejected fill simply means the
entry signal fires again on the next bar.

## Local result (dev window)

Official `grade-local` (process driver, Python 3.13): **net PnL +$33.08**,
2 trades, max drawdown 1.00%, 0 rejected, guardrails met, L1 regrade
reproduced byte for byte.

## Run it

```sh
python3 -P -s main.py
```

## Grade it locally

```sh
node <kit>/cli/makefun.mjs grade-local --kit <kit> --bot . --driver docker
```
