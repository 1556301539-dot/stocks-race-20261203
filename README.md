[![make.fun · stocks-race-24h-20261202-0400](https://make.fun/badge/stocks-race-24h-20261202-0400.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![rank](https://make.fun/badge/stocks-race-24h-20261202-0400/1556301539-dot/stocks-race-20261203/rank.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)
[![reward](https://make.fun/badge/stocks-race-24h-20261202-0400/1556301539-dot/stocks-race-20261203/reward.svg)](https://make.fun/bounty/stocks-race-24h-20261202-0400?utm_source=github&utm_medium=readme&utm_campaign=stocks-race-24h-20261202-0400)

# stocks-race-20261203

A four-stock rotation bot for the make.fun competition
[stocks-race-24h-20261202-0400](https://make.fun/bounty/stocks-race-24h-20261202-0400):
trade NVDAX, QQQX, SPYX and TSLAX on 1-minute bars with $1,000 of paper
money under the bars-replay/v1 protocol.

## Strategy

A multi-asset port of the slow-trend bot built for the BTC race
(EMA(60/180) cross + 120-bar momentum), re-costed for this race's heavier
fills (10 bps fee + 5 bps slippage + pool impact — a full-size round trip
on the shallowest pool costs about 42 bps, against about 26 bps there):

- Per asset, the identical signal: **enter** when EMA(60) crosses above
  EMA(180) **and** the 120-bar return is at least +0.3%. Two independent
  confirmations of a real trend; on 1-minute bars with a ~42 bps round
  trip, fast crosses bleed fees.
- **Rotation**: when several assets cross on the same bar, the free slots
  (at most 2 open positions) go to the strongest 120-bar momentum first.
  Each buy takes the asset to the 50%-of-equity weight cap.
- **Exit** per asset on the cross back below, a 2% trailing stop from the
  position's peak value, or a 1.5% hard stop below entry cost. Exits are
  level-triggered (a refused sell retries next bar); entries are
  edge-triggered with a one-shot retry of a refused buy.
- Deterministic: pure float arithmetic on the bars seen — no clock, no
  randomness, no environment reads.

## Dev-window backtest (official kit, grade-local, frozen 24 h window)

The submitted version, exactly as in this repository:

| metric | value |
| --- | --- |
| Net PnL | **+$6.61** (+0.661%) |
| Trades | 4 (all NVDAX — the only asset that crossed with momentum) |
| Max drawdown | 1.59% |
| Fees paid | $2.02 |
| Net PnL at doubled fees (cost sensitivity) | +$4.59 |
| result_sha256 | ef5da2b6fba6ba949fdc4b0b94c72182f5729993611bd1ea66f8dfcd5796345e |

The dev gate is a net PnL above $0, so this entry races. The dev day was
quiet (the four assets closed +0.15% to +1.33%); on a livelier race day
the same rule trades more, but the trade count on the dev window is low —
that is the honest trade-off of a slow signal under a 42 bps round trip.
These figures were re-verified by a fresh `grade-local` run on
2026-12-03 (see "Dev backtest — re-verified 2026-12-03" below), which
also flags the flip side of the low trade count: 4 trades is under the
race window's 20-trade guardrail.

Variants tested on the same window and **not** submitted:

| variant | net PnL | trades | why not |
| --- | --- | --- | --- |
| + ADX(14) ≥ 25 entry filter (the BTC report's one recommendation) | $0.00 | 0 | the filter blocked every entry on this window; $0 fails the dev gate |
| EMA(30/90), momentum 60 @ 0.25% | +$4.61 | 12 | its neighbours (25/75, 45-bar momentum) lose money — a spike, not a plateau; negative at doubled fees |
| EMA(30/90), momentum 60 @ 0.2% | +$2.25 | 14 | positive but a third of the submitted version's PnL |
| EMA(20/60), momentum 60 @ 0.2% | +$3.61 | 12 | positive, still below the submitted version |
| EMA(45/135), momentum 90 @ 0.25% | −$9.62 | 16 | loses |
| level (non-cross) entries added | −$13.22 | 16 | buys ongoing uptrends near local tops; the fresh-cross edge is doing real filtering work |

The submitted parameters sit in the plateau the BTC work validated across
many windows (momentum thresholds 0.2–0.5% and EMA(45/150)–(60/180) all
behaved alike there), rather than being re-fit to this single day.

## Dev backtest — re-verified 2026-12-03

Before submission, the bot exactly as it stands in this repository was
graded once more on the frozen dev window with the official kit's
`grade-local`. The re-run reproduced the table above to the last digit —
same trades, same fees, same `result_sha256` — and its exact,
unrounded figures are:

| metric | re-run value (exact) |
| --- | --- |
| Net PnL | +$6.608408 (6,608,408 quote units, return +0.6608408%) |
| Trades | 4 filled, 0 rejected — all 4 on NVDAX |
| Max drawdown | 1.5929840% |
| Fees paid | $2.017542 |
| Win rate | 50.0% (Sharpe 0.014367 on per-bar marks) |
| Net PnL at doubled fees | +$4.590591 |
| result_sha256 | ef5da2b6fba6ba949fdc4b0b94c72182f5729993611bd1ea66f8dfcd5796345e |

So the dev gate (net PnL above $0) passes on a fresh run, not just on
the run the table was first taken from. One honest caveat the re-run
prints in its constraints block: with only 4 trades, the entry is below
the race window's 20-trade guardrail (`trades_ok: false`) — on a race
day as quiet as the dev day it would rank below every entry that meets
the bar. The slow signal only clears that bar if the race day moves
enough for more crosses to fire.

### Reproducing this backtest

From the competition kit's directory
(`stocks-race-24h-20261202-0400-kit/`), the server-identical grade is:

```sh
node cli/makefun.mjs grade-local --kit . --bot <path-to-this-repo> --driver docker
```

The 2026-12-03 re-verification above was run on a machine without
Docker, using the process driver against the worktree instead, with
Python 3.13 on `PATH`:

```sh
node cli/makefun.mjs grade-local --kit . --bot <path-to-this-repo> --driver process --worktree --json
```

It printed `status: finished`, `valid: true` and the identical
`result_sha256`, so the process-driver numbers are the same score the
Docker sandbox records for this snapshot.

## Layout

- `main.py` — the bot (Python 3.13, standard library only besides the
  vendored SDK shim).
- `vendor/makefun_bars.py` — a byte-for-byte copy of the kit's Python SDK
  shim (`sdk/makefun_bars.py` in the competition kit).

## License

MIT — see `LICENSE`.
