# DL-006: Alerts, spillover, novelty, and sealing behaviour instead of an effect size

- **Date:** 2026-12-21
- **Status:** Accepted
- **Changes:** DL-001 and DL-004 (what is sealed; ICC no longer sealed)

## Context

The simulator now needs the thing being tested: a "rebalance now" alert,
agents who may or may not act on it, customers who walk to another agent
when turned away, and a ground truth the analysis can be scored against.

## Decisions

**1. Seal behaviour, not an effect size.** The first sealing design
(`relative_effect`, `icc`) set the answer directly. That is backwards: in
real life, nobody chooses the effect. Agents respond, and the effect follows.
`TrueParams` now holds only behaviour:

| Sealed parameter | Prior | Meaning |
|---|---|---|
| `compliance` | 0 in 20% of draws, else U(0.15, 0.80) | Chance an alerted agent acts |
| `rural_compliance_multiplier` | U(0.3, 1.2) | Rural agents may act less, or more |
| `novelty_half_life_days`, `novelty_floor` | 50%: U(7, 28) days and U(0.3, 0.8); else none | Compliance fades towards a floor |
| `spillover_share` | U(0, 0.5) | Turned-away customers who try another agent |

The **true effect** is then measured, not set: `floatlab.simulate.truth`
re-runs the same world with alerts off and compares.

**2. Common random numbers.** Demand, behaviour and spillover use separate
random streams, and every draw has a fixed size. Switching alerts off
changes what agents do but not which customers arrive, so the comparison has
no demand noise. A test checks the pre-period is byte-identical with alerts
on and off, and that zero compliance changes nothing except the SMS column.

**3. Three true estimands, reported separately.**
- *Effect on treated clusters*: what the experiment estimates.
- *Spillover onto control clusters*: the bias cluster randomisation limits.
- *Rollout effect*: alerts for every agent, which is what the memo decides.

These differ whenever customers cross cluster boundaries, which is the point
of measuring all three.

**4. The ICC is no longer sealed.** Real analysts estimate the intra-cluster
correlation from historical data. The power analysis will do the same from
the 365-day pre-period, which is more realistic and one less thing to fake.

**5. The policy under test** (`AlertPolicy`, public and pre-registered):
before opening, alert a treatment agent whose cash is below 0.4 × today's
expected cash-out value, or whose e-float is below 0.4 × expected cash-ins.
This fires on about 20% of agent-days (1.0 fired on 55%, which is spam).
An agent who acts rebalances before opening if its cash share is outside
40–60%, and tops up before midday or evening instead of waiting for an
emergency.

*Stand-in trigger:* until the forecast module exists, "expected" uses each
agent's true activity level, which is an oracle. The forecast replaces it
later, and the experiment then tests the real product. Results with the
oracle are an upper bound on what a forecast-driven alert can do.

**6. Spillover.** A turned-away cash-out customer (float failure or closed
shop) tries one other agent with the sealed share: 70% within the same
cluster, 30% in a neighbouring cluster within 8 km (public assumptions).
The same withdrawal is requested there. If that agent serves it, the
operator keeps the fee. New ground-truth columns: `alert_acted_on` and
`spillover_cash_outs_received`.

**7. The analysis sees only what an operator would see.** The full panel
includes ground-truth columns (`alert_acted_on`, closures, lost fees,
spillover received), and the first would reveal the sealed compliance
directly. `observable(panel)` drops them, and the experiment data generated
from the sealed world will be written in that form only.

**8. Deferred to the calibration-study PR:** planted analysis problems
(sample-ratio mismatch from a logging bug, peeking, subgroup harm
scenarios). They belong with the code that has to detect them.

## Example (not the sealed values)

Full world, half the clusters treated, compliance 0.5, rural multiplier 0.7,
novelty half-life 14 days to a floor of 0.5, spillover 0.25:

| Estimand | True value |
|---|---|
| Effect on treated clusters | −7.7% failure rate |
| Spillover onto control clusters | +0.06% |
| Rollout effect | −7.4% (urban −5.0%, peri-urban −8.2%, rural −8.6%) |
| Alerts per treated agent-day | 20% |
| Alerts acted on | 31% |

Money per agent-week, rollout: operator saves KES 4.8 in fees and spends
KES 1.5 on SMS (**net +3.4**). Agents save KES 2.0 in commission and spend
KES 35.8 more on trips (**net −33.8**). With compliance set to zero, every
effect is exactly 0 and only the SMS cost remains.

## What this means

1. **The policy as designed is a bad deal for agents.** It works by adding
   trips, and trips cost far more than the commission they save. That
   matches DL-005's warning. In real life, compliance would erode, and the
   novelty parameter is one way the sealed world can show that.
2. **The effect is small in absolute terms.** About 8% of a 4% failure rate
   is 0.3 percentage points. The power analysis must show honestly whether
   120 clusters over 8 weeks can detect it. If not, saying so is the result.
3. **The memo's real question becomes who pays,** and whether a
   timing-only policy (move trips earlier without adding any) should be
   tested next. That is a v2 experiment, recorded here so it is not
   forgotten.

## Honest limits

- Acting on an alert is all-or-nothing per day; real agents might partly
  comply, for example by topping up cash but not e-float.
- A walked-over customer tries exactly one other agent, then gives up.
- With the oracle trigger, effects are optimistic.
- Sealing changes nothing about calibration: the baseline world (nobody
  responds, nobody walks over) still meets every DL-003 target. With the
  new random streams the network draw changed, and rural agents are now
  32% of the network, still inside the assumption band.
