# DL-003: Calibration targets for the simulator

- **Date:** 2026-12-01
- **Status:** Accepted

## Context

DL-001 commits the simulator to "calibrated to public aggregates". This entry
fixes, before any simulator code exists, which numbers it must reproduce,
where each came from, and how far each can be trusted. The targets live in
code (`src/floatlab/simulate/targets.py`) so simulator tests can check them,
and a test recomputes the CBK-derived ones from the committed data.

## Sources

| Source | What it gives | Recency | Use |
|---|---|---|---|
| CBK Mobile Payments statistics | Monthly active agents and agent cash-in/cash-out volume and value, Oct 2024–Sep 2026 | Current | Hard targets |
| 2024 FinAccess Household Survey | Mobile money use by residence and sex, frequency, consumer problems (n = 20,871 households, fieldwork Jul–Oct 2024) | Recent | Shapes design; not matched numerically |
| Helix Institute ANA Kenya 2014 | Transactions denied per day, rebalancing time, cash-in/cash-out split (n = 2,128 agents) | **12 years old** | Prior ranges only |
| Global Findex 2025 | Kenya account ownership 90% (2024). Mobile money gender gap of 25% is a **Sub-Saharan Africa** figure, not Kenya | Recent | Context only |

## Targets

**Measured (simulator must land in the band).** CBK, mean of Oct 2025–Sep 2026:

| Target | Value | Band |
|---|---|---|
| Cash-in + cash-out transactions per agent per day | 13.4 | 11–16 |
| KES per cash-in/cash-out transaction | 3,236 | 3,000–3,500 |
| KES of cash-in + cash-out per agent per day | 43,240 | 36,000–50,000 |
| Month-of-year seasonality in daily network volume | within ±4% | ≤ 6% |

**Prior ranges (stale or survey-based).**

| Target | Value | Range | Source |
|---|---|---|---|
| Cash-out share of cash-in/cash-out | 50% | 40–60% | Helix 2014: median 20 of each per day |
| Control-arm cash-out failure rate | 4% | 2–6% | Helix 2014: median 2 denied of 45 daily transactions |
| Minutes to reach a rebalancing point | 10 | 5–30 | Helix 2014: median 10, 95% within 30 |
| Users affected by system downtime | 21.1% | 15–30% | FinAccess 2024 |
| Urban minus rural mobile money use | 12.7 pp | 10–15 | FinAccess 2024: 89.7% vs 77.0% |

**Assumptions (no public source; varied in sensitivity analysis).** Rural
share of agents (25%), within-month peaks (salary days, school fees),
day-of-week pattern, opening float levels, spread of activity across agents,
rural travel-time multiplier, and the ICC.

## What the data says that changes the design

1. **Agents are multiplying faster than the business.** Active agents grew
   58% from Oct 2024 to Sep 2026, while daily cash-in/cash-out volume grew 4%.
   Activity per agent fell from about 19 to about 13 transactions a day. Thin
   per-agent revenue makes the cost of alerts and rebalancing trips matter
   more, so the cost-benefit section must be explicit.
2. **Monthly seasonality is flat.** CBK monthly totals vary by only ±4%, so
   they cannot calibrate the salary-day and school-fee peaks I planned. Those
   become assumptions with a sensitivity range, and the README says so.
3. **Not every failure is a float problem.** FinAccess finds 21.1% of users
   affected by system downtime. Alerts cannot prevent those failures, so the
   simulator models downtime as a separate cause. This dilutes the measurable
   effect and makes the power calculation more honest.
4. **The fairness subgroup is locality, not gender.** FinAccess puts Kenya's
   gender gap in mobile money use at 1.8 pp, while the rural–urban gap is
   12.7 pp. The pre-registered inclusion guardrail stays on rural agents.
   Findex's 25% gender gap is a regional figure and is not used for Kenya.
5. **Mean is not median.** CBK figures give means per registered agent. Helix
   reported a median of 45 transactions a day in 2014, so activity is likely
   very uneven, with many near-dormant tills. The simulator uses a heavy-tailed
   distribution matched to the CBK mean.
6. **Change to DL-001 defaults.** `SimulationConfig` currently assumes 35%
   rural agents. Helix found 22% in 2014. The default moves to 25% in the
   simulator PR, labelled as an assumption.

## Data quality notes

- CBK does not define "active agents". If one shop serving two providers
  counts twice, per-outlet activity is higher than these figures suggest.
- March 2026 shows 621,389 agents, out of line with February (507,383) and
  April (548,010). Treated as a reporting anomaly. Excluding it moves the
  12-month mean from 13.4 to 13.6 transactions a day, inside the band.
- Helix 2014 counts denials from all causes, not only float, and predates the
  current agent network. It sets ranges, not targets.

## Licences and terms

| Source | Terms found | Action |
|---|---|---|
| CBK statistics page | No licence stated; "© Central Bank of Kenya" | Commit only the 24 monthly totals, with attribution. Remove and keep a fetch script instead if CBK objects |
| FinAccess 2024 report | Not checked in detail | Cite figures; no data committed |
| Helix ANA 2014 | Published report | Cite figures; no data committed |
| Global Findex | Check the download page | Context only; no data committed |

## Consequences

- The simulator PR is done only when its output passes the measured bands
  and the prior ranges, checked by tests.
- The Limitations section lists every assumption above.
- Recalibrating later means updating the CSV, the targets and this entry
  together, as a new DL entry.
