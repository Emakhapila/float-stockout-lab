"""Data contracts for floatlab.

Definition first: every table the simulator writes and every config the
analysis reads is defined here before any logic uses it. The same models
become the request/response schemas of the v2 API.

Units: money in Kenyan shillings (KES), whole numbers. Dates are calendar
days in Africa/Nairobi.
"""

from __future__ import annotations

from datetime import date
from enum import StrEnum

from pydantic import BaseModel, ConfigDict, Field, model_validator


class Locality(StrEnum):
    """Where an agent operates. Drives demand level and rebalancing distance."""

    URBAN = "urban"
    PERI_URBAN = "peri_urban"
    RURAL = "rural"


class Arm(StrEnum):
    """Experiment arm, assigned at cluster level."""

    CONTROL = "control"
    TREATMENT = "treatment"


class _Frozen(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")


# --------------------------------------------------------------------------
# Simulator output: one row per agent per day
# --------------------------------------------------------------------------


class AgentDay(_Frozen):
    """One mobile money agent on one day. Grain of the core fact table."""

    agent_id: str = Field(min_length=1)
    cluster_id: str = Field(min_length=1, description="Market/town; unit of randomisation")
    day: date
    locality: Locality
    arm: Arm
    opening_efloat_kes: int = Field(ge=0)
    opening_cash_kes: int = Field(ge=0)
    cash_out_requests: int = Field(ge=0)
    cash_out_requested_kes: int = Field(ge=0)
    failed_cash_outs: int = Field(ge=0, description="Requests the agent could not serve")
    failed_cash_outs_downtime: int = Field(
        ge=0, description="Subset of failed_cash_outs caused by system downtime, not float"
    )
    failed_cash_outs_evening: int = Field(
        ge=0, description="Subset of failed_cash_outs in the evening period (15:00-19:00)"
    )
    cash_in_requests: int = Field(ge=0)
    failed_cash_ins: int = Field(ge=0, description="Cash-ins refused for lack of e-float")
    alert_sent: bool
    rebalance_trips: int = Field(ge=0)
    # Ground truth only (DL-006): the operator sees alerts and trips, not intent,
    # and cannot tell a walked-over customer from a regular one.
    alert_acted_on: bool
    spillover_cash_outs_received: int = Field(ge=0)
    minutes_closed_for_trips: int = Field(ge=0)
    # Ground truth only: customers who found the shop closed never reach the
    # operator's logs, so the analysis must not use these two columns directly.
    cash_outs_lost_while_closed: int = Field(ge=0)
    lost_fee_kes: int = Field(
        ge=0, description="Withdrawal fees foregone on float failures and closures (operator)"
    )
    lost_commission_kes: int = Field(
        ge=0, description="Agent commission foregone on float failures and closures"
    )

    @model_validator(mode="after")
    def _check_consistency(self) -> AgentDay:
        if self.failed_cash_outs > self.cash_out_requests:
            raise ValueError("failed_cash_outs cannot exceed cash_out_requests")
        if self.failed_cash_outs_downtime > self.failed_cash_outs:
            raise ValueError("failed_cash_outs_downtime cannot exceed failed_cash_outs")
        if self.failed_cash_outs_evening > self.failed_cash_outs:
            raise ValueError("failed_cash_outs_evening cannot exceed failed_cash_outs")
        if self.rebalance_trips == 0 and self.minutes_closed_for_trips > 0:
            raise ValueError("minutes_closed_for_trips requires a rebalancing trip")
        if self.failed_cash_ins > self.cash_in_requests:
            raise ValueError("failed_cash_ins cannot exceed cash_in_requests")
        if self.alert_sent and self.arm is Arm.CONTROL:
            raise ValueError("control agents never receive alerts")
        if self.alert_acted_on and not self.alert_sent:
            raise ValueError("alert_acted_on requires alert_sent")
        if self.spillover_cash_outs_received > self.cash_out_requests:
            raise ValueError("spillover_cash_outs_received cannot exceed cash_out_requests")
        return self

    @property
    def failure_rate(self) -> float | None:
        """Primary metric at row level. None when there were no requests."""
        if self.cash_out_requests == 0:
            return None
        return self.failed_cash_outs / self.cash_out_requests


# --------------------------------------------------------------------------
# Configs
# --------------------------------------------------------------------------


class SimulationConfig(_Frozen):
    """Public knobs of the simulator. Committed to the repo; not secret."""

    n_clusters: int = Field(default=120, ge=4)
    agents_per_cluster_min: int = Field(default=3, ge=1)
    agents_per_cluster_max: int = Field(default=15, ge=1)
    locality_shares: dict[Locality, float] = Field(
        default_factory=lambda: {
            Locality.URBAN: 0.45,
            Locality.PERI_URBAN: 0.30,
            Locality.RURAL: 0.25,  # assumption, see DL-003
        },
        description="Share of clusters by locality; agents per cluster share one distribution",
    )
    start_day: date = date(2025, 1, 1)
    pre_period_days: int = Field(default=365, ge=28, description="History for forecast/CUPAC")
    experiment_days: int = Field(default=56, ge=7)
    seed: int = 20261124

    @model_validator(mode="after")
    def _check(self) -> SimulationConfig:
        if self.agents_per_cluster_min > self.agents_per_cluster_max:
            raise ValueError("agents_per_cluster_min must be <= agents_per_cluster_max")
        if abs(sum(self.locality_shares.values()) - 1.0) > 1e-9:
            raise ValueError("locality_shares must sum to 1")
        return self


class TrueParams(_Frozen):
    """How agents and customers really respond to alerts: the sealed ground truth.

    Drawn at random, written to sealed/true_params.json and committed only as
    a SHA-256 hash until the pre-registered analysis has run (DL-006).

    These are behaviours, not a target effect size. The true effect on the
    failure rate is whatever these behaviours produce, measured by re-running
    the same world with and without alerts (``floatlab.simulate.truth``).
    """

    compliance: float = Field(
        ge=0.0, le=1.0, description="Chance an alerted agent acts on the alert (0 = null effect)"
    )
    rural_compliance_multiplier: float = Field(
        ge=0.0, le=2.0, description="Rural compliance = compliance x this (capped at 1)"
    )
    novelty_half_life_days: float | None = Field(
        default=None, gt=0.0, description="None = compliance does not fade"
    )
    novelty_floor: float = Field(
        default=1.0, ge=0.0, le=1.0, description="Long-run share of initial compliance"
    )
    spillover_share: float = Field(
        ge=0.0,
        le=1.0,
        description="Share of turned-away cash-out customers who try another nearby agent",
    )

    @model_validator(mode="after")
    def _check_novelty(self) -> TrueParams:
        if self.novelty_half_life_days is None and self.novelty_floor != 1.0:
            raise ValueError("novelty_floor needs novelty_half_life_days")
        return self

    def compliance_on(self, day_index: int, rural: bool) -> float:
        """Compliance ``day_index`` days after the experiment starts."""
        base = self.compliance * (self.rural_compliance_multiplier if rural else 1.0)
        if self.novelty_half_life_days is not None:
            decay = 0.5 ** (day_index / self.novelty_half_life_days)
            base *= self.novelty_floor + (1.0 - self.novelty_floor) * decay
        return min(base, 1.0)
