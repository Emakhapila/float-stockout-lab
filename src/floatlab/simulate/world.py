"""Behavioural assumptions of the simulated world (see DL-004).

These are public and committed. They are NOT the sealed ground truth: the
treatment effect, ICC target, novelty and spillover live in
``floatlab.schemas.TrueParams``. Every field here is either matched to a
DL-003 target or labelled as an assumption to vary in sensitivity analysis.
"""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field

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

    # --- Float behaviour (assumptions, tuned to Helix 2014 failure range) ------
    capital_days_mean: float = Field(
        default=1.5,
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

    # --- System downtime (FinAccess 2024: 21.1% of users affected) -------------
    downtime_day_probability: float = Field(default=0.05, ge=0, le=1)
    downtime_fraction_max: float = Field(
        default=0.15, ge=0, le=1, description="Max share of a day's transactions hit by an outage"
    )

    # --- Engine -----------------------------------------------------------------
    max_txn_per_agent_day: int = Field(default=400, ge=10, description="Safety cap")
