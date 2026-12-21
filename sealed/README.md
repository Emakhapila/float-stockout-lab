# Sealed ground truth

How agents and customers really respond to alerts (compliance, how fast it
fades, how many customers walk to another agent) is drawn at random and hidden
from me until the pre-registered analysis has run. The true effect is whatever
that behaviour produces (DL-006).

| File | Committed? | Purpose |
|---|---|---|
| `COMMITMENT.sha256` | Yes, before the pre-registration | SHA-256 of the salted parameters |
| `true_params.json` | **No** until unsealing (git-ignored, blocked by a pre-commit hook) | The actual parameters |

Order of operations:

1. `python -m floatlab.sealing seal`
2. Commit `COMMITMENT.sha256`.
3. Write and tag the pre-registration, including the cluster assignment.
4. Generate the experiment data from the sealed world. The command writes the
   observable panel only and never prints the parameters (next PR).
5. Run the analysis exactly as pre-registered.
6. `python -m floatlab.sealing verify`, then commit `true_params.json`, measure
   the true effects (`floatlab.simulate.truth`) and compare.

Rules while sealed:

- Do not open `true_params.json`, in VS Code or anywhere else.
- Back it up without opening it (copy the file to a USB stick or a private
  cloud folder). If it is lost before step 6, the blind is broken: record that
  in the decision log rather than re-sealing quietly.
- Never analyse the full panel; use `observable(panel)`, which drops the
  ground-truth columns.
