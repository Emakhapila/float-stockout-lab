"""Compare a simulated panel with the DL-003 targets."""

from __future__ import annotations

from dataclasses import dataclass

import pandas as pd

from floatlab.simulate.targets import Evidence, Target, get


@dataclass(frozen=True)
class Check:
    target: Target
    observed: float

    @property
    def ok(self) -> bool:
        return self.target.contains(self.observed)


def _month_index_range(df: pd.DataFrame) -> float:
    daily = (
        df.assign(total=df["cash_out_requests"] + df["cash_in_requests"])
        .groupby("day")["total"]
        .sum()
    )
    months = pd.to_datetime(pd.Series(daily.index)).dt.month.to_numpy()
    by_month = daily.groupby(months).mean()
    return float((by_month / by_month.mean() - 1).abs().max())


def calibration_report(df: pd.DataFrame) -> list[Check]:
    """Observed value for every target the panel can measure."""
    cico = df["cash_out_requests"] + df["cash_in_requests"]
    kes_per_txn = df["cash_out_requested_kes"].sum() / df["cash_out_requests"].sum()
    control = df[df["arm"] == "control"]
    agents = df.drop_duplicates("agent_id")
    checks = [
        Check(get("cico_txn_per_agent_day"), float(cico.mean())),
        Check(get("kes_per_cico_txn"), float(kes_per_txn)),
        Check(get("kes_per_agent_day"), float(cico.mean() * kes_per_txn)),
        Check(get("cash_out_share_of_cico"), float(df["cash_out_requests"].sum() / cico.sum())),
        Check(
            get("baseline_cash_out_failure_rate"),
            float(control["failed_cash_outs"].sum() / control["cash_out_requests"].sum()),
        ),
        Check(get("rural_share_of_agents"), float((agents["locality"] == "rural").mean())),
    ]
    if df["day"].nunique() >= 365:
        checks.append(Check(get("month_of_year_index_range"), _month_index_range(df)))
    return checks


def format_report(checks: list[Check]) -> str:
    lines = [f"{'target':34} {'observed':>12} {'band':>21}  evidence    ok"]
    for c in checks:
        t = c.target
        band = f"[{t.low:g}, {t.high:g}]"
        mark = "yes" if c.ok else "NO"
        lines.append(f"{t.name:34} {c.observed:12.4g} {band:>21}  {t.evidence:10}  {mark}")
    return "\n".join(lines)


def must_pass(checks: list[Check]) -> list[Check]:
    """Failed checks on measured and stale targets (assumptions are reported only)."""
    hard = {Evidence.MEASURED, Evidence.STALE}
    return [c for c in checks if c.target.evidence in hard and not c.ok]
