# DL-005: Time of day, trip costs, money and geography

- **Date:** 2026-12-01
- **Status:** Accepted
- **Changes:** DL-004 (daily grain, opening-only rebalancing, 28th–3rd payday)

## Context

An outside review of the plan made three points worth acting on: stockouts
bunch up in the evening rush, a rebalancing trip has a real cost, and
success should be measured in money, not only in failure rates. The spillover
check planned for part 2 also needs to know which clusters sit next to each
other. All four are added before the alert effect, so the effect is built
on a realistic world.

## Decisions

**1. Three periods a day.** Morning (07–11), midday (11–15) and evening
(15–19), carrying 28%, 27% and 45% of transactions. Before opening, agents
rebalance as before. Before midday and evening, only an agent in trouble
(cash or e-float share below 10%) may make a trip, at half the usual chance.
The new column `failed_cash_outs_evening` records evening failures. The
evening shares are assumptions.

**2. A trip closes the shop.** Round trips take a median of 25 minutes
(urban), 40 (peri-urban) and 80 (rural), with random spread. Customers who
arrive while the shop is closed are lost. They never reach the operator's
logs, so `cash_outs_lost_while_closed` is ground truth only and the analysis
must not use it. Trip times extend Helix 2014 (one way: median 10 minutes,
95% within 30); the rural figure is an assumption.

**3. Money, from two perspectives.**

| Item | Value | Evidence |
|---|---|---|
| Customer withdrawal fee (operator revenue lost per failed cash-out) | Safaricom tariff, KES 11–309 by band | Measured: Safaricom M-PESA charges page, read 2026-12-01 |
| Agent commission per cash-out | KES 5–200 by band | **Low confidence**: secondary source (Streamline Newsroom, July 2026) with missing bands and arithmetic errors. Missing bands take the next lower value |
| Round-trip fare | KES 100 urban, 150 peri-urban, 300 rural | Assumption |
| Alert SMS | KES 1 | Assumption |

`lost_fee_kes` and `lost_commission_kes` cover float failures and closures.
Downtime failures are excluded because no alert can prevent them.
`value_ledger()` turns a panel into operator and agent costs.

**Decision rule (to be pre-registered).** The failure rate stays the primary
metric: it is what customers feel, and the experiment can detect it. The
ship decision uses **net value**: fees recovered minus SMS costs for the
operator, with the agents' net (commission recovered minus extra trip costs)
as a guardrail. An alert that only works by sending agents on loss-making
trips will be ignored in real life.

**4. Payday window widened** from the 28th–3rd to the 25th–5th, and made
cash-out heavy (cash-out share +6 points). Neither window is sourced; both
are sensitivity knobs. Without the cash-out shift, paydays raised cash-ins
and cash-outs equally and stockouts did not rise, which contradicts the
domain logic.

**5. Geography.** Clusters get coordinates in a 150 km square region:
urban clusters within about 3 km of one of four towns, peri-urban within
about 12 km, rural anywhere. `Network.neighbours(radius_km)` lists adjacent
clusters, and each run saves `clusters.parquet` next to the panel.

**6. Forecast commitment.** Interval coverage will be reported separately
for payday-window days and other days, because overall 90% coverage can
hide poor coverage on the spikes that matter most.

## Result (default seed)

Calibration targets all pass. Working capital was retuned from 1.5 to 1.6
days to keep the control failure rate near 4%.

| | Urban | Peri-urban | Rural |
|---|---|---|---|
| Cash-out failure rate | 2.8% | 3.7% | 7.5% |
| Trips per agent-week | 2.4 | 2.1 | 1.6 |
| Minutes closed per trip | 27 | 43 | 87 |
| Operator fees lost per agent-week (KES) | 159 | 203 | 247 |
| Agent commission lost per agent-week (KES) | 54 | 69 | 84 |
| Agent trip costs per agent-week (KES) | 240 | 315 | 468 |

Overall: 3.9% of cash-outs fail. 53% of failures happen in the evening,
which carries 45% of volume. Paydays fail 4.6% of the time against 3.3% on
other days. Downtime causes about 10% of failures, and 1.3% of would-be
cash-outs are lost while shops are closed.

## What this changes in the story

**Incentives are misaligned.** A failed cash-out costs the operator about
three times what it costs the agent, and a trip costs the agent far more
than the commission a typical stockout loses. Agents therefore rebalance
less than the operator would like, which fits field evidence of agents
rationing float. It implies:

- An alert that asks for *more* trips will probably lose agents money. The
  realistic win is *better-timed* trips (before the evening and before
  paydays), not extra ones.
- The memo should consider who pays: an operator-funded trip or e-float
  credit may matter more than the alert itself.

These conclusions rest on the low-confidence commission table and assumed
fares, so the sensitivity analysis must vary both before the memo relies on
them.

## Honest limits

- The intraday shares, trip times, fares and payday shift are assumptions.
- Lost-while-closed customers simply disappear. Walking to a neighbour comes
  with spillover in part 2.
- The simulator is about 2.5 times slower (about 11 seconds here, roughly
  50 on a laptop), still fine for the calibration study's hundreds of runs
  if they run in CI or overnight.
