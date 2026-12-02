# Tide Rider — stocks-race-24h-20261202-0400

[![make.fun](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun rank](https://make.fun/badge/stocks-race-24h-20261202-0400/icandoitone/makefun-stocks-race-24h-20261202-0400-01/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)
[![make.fun reward](https://make.fun/badge/stocks-race-24h-20261202-0400/icandoitone/makefun-stocks-race-24h-20261202-0400-01/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400)

Entry for the make.fun bounty "Race a tokenized stock trading bot live for 24 hours"
($100 pot, 50 places, 1st place $20). The bot trades four tokenized US stocks
and ETFs on Solana — NVDAX, QQQX, SPYX and TSLAX — against USDC, minute by
minute, starting from $1,000 of paper money.

## The strategy, in plain words

Ride multi-hour trends and cut losers fast. For each stock the bot watches the
60-minute return of the close:

- **Enter:** buy when a stock has risen more than 60 bps in the last hour and
  its close sits above its 60-bar exponential average. Each buy is about a
  quarter of equity, scaled up for calm stocks and down for jumpy ones (never
  more than 40% of equity in one name).
- **Exit:** sell everything when the 60-minute return turns below −40 bps,
  when the gain from entry tops +300 bps, when the loss passes −250 bps, when
  the price trails 120 bps off its peak since entry, or after 360 bars.
- **Top-ups:** a winning position gets up to two half-size top-ups while the
  momentum is still confirming and the position is in profit.
- **Discipline:** long only, no leverage, at most 16 orders per reply, every
  order capped at 300 bps of slippage from the latest close, and a 5-bar
  cooldown after selling before re-entering the same stock.

## Dev-window result

Graded locally with the kit's `grade-local` on the published 24-hour dev
window (1,440 one-minute bars per asset):

- **Net PnL: +$13.48 USDC** (after all fees, slippage and price impact)
- **Trades: 26** (comfortably above the 20-trade guardrail)
- **Maximum drawdown: 0.75%** (far under the 25% guardrail)
- **Guardrails: all compliant** (trades, drawdown); zero rejected orders
- **Determinism: verified** — two independent local grades produce
  byte-identical action logs (sha256 `8fb3ccd64444fad58544610b47bebf4547516fa1a859f5b2bb494dc64774bdd3`)

The parameters were picked for robustness, not for a single lucky point:
every one-parameter move from the chosen values (entry 55–65 bps,
take-profit 250–400 bps, exit −35/−45 bps, momentum look 45–90 bars,
trend average 30–120 bars, sizing 0.20–0.30) still ends the dev window
profitable, between +$4.30 and +$15.12, with 22–32 trades and drawdown
under 1.3%.

## How to run it

The bot speaks `agent-fun/bars-replay/v1` (newline-delimited JSON on
stdin/stdout) and runs on Python 3.13, standard library only, with the
kit's SDK shim vendored under `vendor/`:

```sh
python3 -P -s main.py
```

It is fully deterministic: it reads only the bars the harness sends — no
clock, no network, no files outside the repository, no unseeded randomness —
so two runs on the same data produce byte-identical action logs.

## Files

- `main.py` — the bot
- `vendor/makefun_bars.py` — the kit's Python SDK shim, byte-for-byte, as the
  rules allow
- `README.md`, `LICENSE` (MIT), `.makefun/owner.json`

License: MIT.
