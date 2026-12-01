# Calibration data

`cbk_mobile_payments.csv` holds the monthly national figures from the Central
Bank of Kenya's Mobile Payments page (https://www.centralbank.go.ke/?p=578),
copied by hand on 2026-12-01. Columns:

| Column | Meaning on the CBK page |
|---|---|
| `active_agents` | "Active Agents" (not defined by CBK) |
| `agent_cico_transactions_millions` | "Total Agent Cash in Cash Out" volume, millions |
| `agent_cico_value_kes_billions` | "Total Agent Cash in Cash Out" value, KES billions |

These are agent cash-in/cash-out figures only, not all mobile money
transactions. Source: Central Bank of Kenya. The page states no licence; see
DL-003 for how the figures are used.

Known issue: March 2026 shows 621,389 agents, between 507,383 (Feb) and
548,010 (Apr). Treated as a reporting anomaly; it does not change the
12-month targets materially.
