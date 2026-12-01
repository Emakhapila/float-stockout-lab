"""Calibration targets the simulator must reproduce (see DL-003).

Each target says where its number came from and how much to trust it, so a
reviewer can see which parts of the simulated world are measured and which
are my assumptions. Simulator tests check its output against the bands here.
"""

from __future__ import annotations

from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Evidence(StrEnum):
    """How much a target can be trusted."""

    MEASURED = "measured"  # recent official statistics; simulator must match
    SURVEY = "survey"  # recent survey; shapes the design, not matched numerically
    STALE = "stale"  # older study; used as a prior range only
    ASSUMPTION = "assumption"  # no public source; varied in sensitivity analysis


class Target(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    name: str
    value: float
    low: float
    high: float
    unit: str
    evidence: Evidence
    source: str = Field(min_length=1)
    note: str = ""

    @model_validator(mode="after")
    def _check_band(self) -> Target:
        if not self.low <= self.value <= self.high:
            raise ValueError(f"{self.name}: value must lie within [low, high]")
        return self

    def contains(self, observed: float) -> bool:
        return self.low <= observed <= self.high


_CBK = "CBK Mobile Payments statistics, Oct 2025-Sep 2026 (docs/calibration/)"
_HELIX = "Helix Institute, Agent Network Accelerator Kenya Country Report 2014 (n=2,128 agents)"
_FINACCESS = "2024 FinAccess Household Survey (CBK, KNBS, FSD Kenya), main report"

TARGETS: tuple[Target, ...] = (
    Target(
        name="cico_txn_per_agent_day",
        value=13.4,
        low=11.0,
        high=16.0,
        unit="cash-in + cash-out transactions per agent per day (mean)",
        evidence=Evidence.MEASURED,
        source=_CBK,
        note="Monthly range 12.3-15.2. Mean over agents, not median.",
    ),
    Target(
        name="kes_per_cico_txn",
        value=3236.0,
        low=3000.0,
        high=3500.0,
        unit="KES per cash-in/cash-out transaction (mean)",
        evidence=Evidence.MEASURED,
        source=_CBK,
    ),
    Target(
        name="kes_per_agent_day",
        value=43240.0,
        low=36000.0,
        high=50000.0,
        unit="KES of cash-in + cash-out per agent per day (mean)",
        evidence=Evidence.MEASURED,
        source=_CBK,
    ),
    Target(
        name="month_of_year_index_range",
        value=0.04,
        low=0.0,
        high=0.06,
        unit="max |monthly daily-volume index - 1|",
        evidence=Evidence.MEASURED,
        source="CBK Mobile Payments statistics, Oct 2024-Sep 2026",
        note="Month-level seasonality is flat (0.97-1.04). Within-month peaks are assumptions.",
    ),
    Target(
        name="cash_out_share_of_cico",
        value=0.50,
        low=0.40,
        high=0.60,
        unit="share of cash-in/cash-out transactions that are cash-outs",
        evidence=Evidence.STALE,
        source=_HELIX,
        note="Median 20 cash-ins and 20 cash-outs per MNO agent per day in 2014.",
    ),
    Target(
        name="baseline_cash_out_failure_rate",
        value=0.04,
        low=0.02,
        high=0.06,
        unit="share of cash-out requests denied (control arm)",
        evidence=Evidence.STALE,
        source=_HELIX,
        note="Median 2 denied of 45 daily transactions in 2014; causes not separated.",
    ),
    Target(
        name="rebalance_minutes_median",
        value=10.0,
        low=5.0,
        high=30.0,
        unit="minutes to reach a rebalancing point (median, all agents)",
        evidence=Evidence.STALE,
        source=_HELIX,
        note="95% within 30 minutes. Rural multiplier is an assumption.",
    ),
    Target(
        name="rural_share_of_agents",
        value=0.25,
        low=0.15,
        high=0.40,
        unit="share of agents in rural clusters",
        evidence=Evidence.ASSUMPTION,
        source="No current source. Helix 2014 found 22%; agent count has since grown.",
    ),
    Target(
        name="downtime_affected_users",
        value=0.211,
        low=0.15,
        high=0.30,
        unit="share of mobile money users reporting system downtime",
        evidence=Evidence.SURVEY,
        source=_FINACCESS,
        note="Downtime failures cannot be prevented by float alerts; modelled separately.",
    ),
    Target(
        name="usage_urban_minus_rural_pp",
        value=12.7,
        low=10.0,
        high=15.0,
        unit="percentage points (urban 89.7% vs rural 77.0% use mobile money)",
        evidence=Evidence.SURVEY,
        source=_FINACCESS,
    ),
)


def get(name: str) -> Target:
    """Look up a target by name."""
    for target in TARGETS:
        if target.name == name:
            return target
    raise KeyError(name)
