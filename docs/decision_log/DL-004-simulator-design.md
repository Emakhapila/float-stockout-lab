# DL-004: Simulator design, part 1 (network, demand, float)

- **Date:** 2026-12-01
- **Status:** Accepted

## Context

DL-003 fixed the targets. This entry records how the simulator produces an
agent-day panel that meets them, and which behaviour is assumed rather than
measured. Part 2 (alerts, novelty, spillover, planted problems) gets its own
entry.

## Decision

**Mechanism.** Each agent holds working capital split between cash and
e-float. A cash-out moves money from cash to e-float; a cash-in does the
reverse. Capital is therefore conserved, and a stockout means the *split* is
wrong, not that the agent is out of money. This is the real mechanism a
rebalancing alert can act on.

**Daily cycle.**
1. Before opening, an agent whose cash share is below 25% or above 75%
   makes a rebalancing trip with a probability that depends on locality
   (urban 0.9, peri-urban 0.7, rural 0.45), restoring its preferred split.
2. Demand: a negative binomial count of transactions around the agent's
   activity level × day-of-week × day-of-month × holiday × market day.
3. Transactions are served one at a time in random order, vectorised across
   agents, so a cash-in can rescue a later cash-out.
4. On rare outage days (5% of days), a share of transactions fails for every
   agent regardless of float, recorded separately as downtime failures.

**Structure.** Clusters are drawn by locality (45% urban, 30% peri-urban,
25% rural). Activity varies by locality, cluster and agent (heavy-tailed,
then rescaled so the network mean equals the CBK target exactly).
Peri-urban and rural clusters have a weekly market day.

**Tuning.** One parameter was tuned: working capital of 1.5 days of expected
transaction value, chosen so the control failure rate sits near the 4%
centre of the Helix range. Everything else is set from DL-003 or stated as
an assumption in `simulate/world.py`.

**Storage.** Runs are written to `data/sim/<run_id>/`, where `run_id` hashes
the config, world parameters and package version. Existing runs are never
overwritten, and each run has a manifest.

## Result (default seed, 1,102 agents, 421 days)

| Target | Observed | Band | OK |
|---|---|---|---|
| Transactions per agent-day | 13.8 | 11–16 | Yes |
| KES per transaction | 3,234 | 3,000–3,500 | Yes |
| Cash-out share | 0.48 | 0.40–0.60 | Yes |
| Control cash-out failure rate | 4.1% | 2–6% | Yes |
| Month-of-year seasonality | ±2.2% | ≤ 6% | Yes |

Failure rate by locality: urban 3.0%, peri-urban 3.9%, rural 7.9%.
Downtime causes about 11% of failed cash-outs.

## Honest limits

- **The rural gap is built in, not discovered.** Rural agents fail more
  because I assumed they rebalance less often and trade less. It is a
  plausible story, consistent with longer travel, but no current data
  confirms its size.
- **KES per agent-day is not an independent check.** It is the product of
  the two other CBK targets.
- **No intraday rebalancing.** Agents only rebalance before opening, so
  stockouts late in the day are probably overstated.
- **No customer response yet.** A failed customer simply disappears. Moving to
  a nearby agent is spillover, added in part 2.
- **Cluster correlation is not yet tied to the sealed ICC.** Part 2 links
  the cluster effect to `TrueParams.icc`.
- **Schema change.** `AgentDay` gained `failed_cash_outs_downtime`,
  `cash_in_requests` and `failed_cash_ins`, and the default rural share moved
  from 35% to 25% (DL-003).

## Consequences

- `python -m floatlab.simulate` reproduces the panel and exits non-zero if a
  measured or stale target is missed, so CI catches calibration drift.
- Sensitivity analysis later varies the assumptions above, especially the
  rural rebalancing probability, because the fairness conclusions depend on it.
