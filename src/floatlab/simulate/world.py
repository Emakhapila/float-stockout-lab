"""Behavioural assumptions of the simulated world (see DL-004).

These are public and committed. They are NOT the sealed ground truth: the
treatment effect, ICC target, novelty and spillover live in
``floatlab.schemas.TrueParams``. Every field here is either matched to a
DL-003 target or labelled as an assumption to vary in sensitivity analysis.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, model_validator

from floatlab.schemas import Locality


class WorldParams(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    # --- Demand (matched to CBK, DL-003) --------------------------------------
    mean_cico_per_agent_day: float = Field(default=13.4, gt=0, description="CBK target")
    mean_kes_per_txn: float = Field(default=3236.0, gt=0, description="CBK target")
    txn_size_sigma: float = Field(default=0.9, gt=0, description="Log-normal spread of amounts")

    # --- Demand (assumptions) -------------------------------------------------
    locality_activity: dict[Locality, float] = Field(
        default_factory=lambda: {
            Locality.URBAN: 1.2,
            Locality.PERI_URBAN: 1.0,
            Locality.RURAL: 0.7,
        },
        description="Relative activity; FinAccess shows lower rural use",
    )
    agent_activity_sigma: float = Field(
        default=0.8, ge=0, description="Log-normal spread across agents (many quiet tills)"
    )
    cluster_activity_sigma: float = Field(default=0.3, ge=0)
    count_dispersion: float = Field(
        default=6.0, gt=0, description="Negative binomial size; lower = burstier days"
    )
    cash_out_share_mean: float = Field(default=0.5, gt=0, lt=1, description="Helix 2014 prior")
    cash_out_share_concentration: float = Field(default=40.0, gt=0)
    market_day_multiplier: float = Field(
        default=1.3, ge=1, description="Weekly market day in peri-urban and rural clusters"
    )
    school_fee_cash_out_shift: float = Field(
        default=-0.08, description="Cash-out share shift in fee weeks (more cash-ins)"
    )
    payday_cash_out_shift: float = Field(
        default=0.06, description="Cash-out share shift in the payday window (salaries withdrawn)"
    )

    # --- Float behaviour (assumptions, tuned to Helix 2014 failure range) ------
    capital_days_mean: float = Field(
        default=1.6,
        gt=0,
        description="Working capital as days of expected value; tuned so failures are ~4%",
    )
    capital_days_sigma: float = Field(default=0.35, ge=0)
    rebalance_threshold: float = Field(
        default=0.25, gt=0, lt=0.5, description="Trip when cash or e-float share falls below this"
    )
    rebalance_probability: dict[Locality, float] = Field(
        default_factory=lambda: {
            Locality.URBAN: 0.9,
            Locality.PERI_URBAN: 0.7,
            Locality.RURAL: 0.45,
        },
        description="Chance an agent below threshold makes a trip before opening",
    )
    emergency_threshold: float = Field(
        default=0.10,
        gt=0,
        lt=0.5,
        description="Mid-day trip only when cash or e-float share falls below this",
    )
    emergency_trip_factor: float = Field(
        default=0.5,
        ge=0,
        le=1,
        description="Mid-day trips are this much less likely than opening trips",
    )

    # --- Geography (assumptions; needed for spillover checks, DL-005) -----------
    region_km: float = Field(default=150.0, gt=0, description="Side of the square region")
    n_towns: int = Field(default=4, ge=1)
    urban_spread_km: float = Field(default=3.0, gt=0, description="Urban clusters around a town")
    peri_urban_spread_km: float = Field(default=12.0, gt=0)

    # --- Spillover (DL-006). How many customers walk over is sealed; where they go is not.
    spillover_radius_km: float = Field(
        default=8.0, gt=0, description="Neighbouring clusters a customer may walk or ride to"
    )
    cross_cluster_spill_share: float = Field(
        default=0.3,
        ge=0,
        le=1,
        description="Of customers who try elsewhere, share who go to a neighbouring cluster",
    )

    # --- Time of day (assumptions; DL-005) ---------------------------------------
    period_names: tuple[str, ...] = ("morning", "midday", "evening")
    period_minutes: tuple[int, ...] = (240, 240, 240)  # 07-11, 11-15, 15-19
    period_volume_share: tuple[float, ...] = (0.28, 0.27, 0.45)  # evening rush

    # --- Trip duration: shop is closed while the agent travels (DL-005) ---------
    trip_minutes: dict[Locality, float] = Field(
        default_factory=lambda: {
            Locality.URBAN: 25.0,
            Locality.PERI_URBAN: 40.0,
            Locality.RURAL: 80.0,
        },
        description="Median round trip incl. queue. Helix 2014: one way median 10 min, "
        "95% within 30; rural assumed longer",
    )
    trip_minutes_sigma: float = Field(default=0.4, ge=0)

    # --- System downtime (FinAccess 2024: 21.1% of users affected) -------------
    downtime_day_probability: float = Field(default=0.05, ge=0, le=1)
    downtime_fraction_max: float = Field(
        default=0.15, ge=0, le=1, description="Max share of a day's transactions hit by an outage"
    )

    # --- Engine -----------------------------------------------------------------
    max_txn_per_agent_day: int = Field(default=400, ge=10, description="Safety cap")

    @model_validator(mode="after")
    def _check_periods(self) -> WorldParams:
        k = len(self.period_names)
        if not (len(self.period_minutes) == len(self.period_volume_share) == k):
            raise ValueError("period_names, period_minutes and period_volume_share must align")
        if abs(sum(self.period_volume_share) - 1.0) > 1e-9:
            raise ValueError("period_volume_share must sum to 1")
        if self.emergency_threshold >= self.rebalance_threshold:
            raise ValueError("emergency_threshold must be below rebalance_threshold")
        return self
