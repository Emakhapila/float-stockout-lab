"""Money: what a failed cash-out costs, and what a rebalancing trip costs.

Two perspectives, because both decide whether alerts work:

* **Operator** loses the customer's withdrawal fee when a cash-out fails and
  pays for each alert SMS. It decides whether to roll alerts out.
* **Agent** loses commission on a failed cash-out and pays for each trip
  (fare plus trading time). If trips cost agents more than they earn back,
  agents will ignore alerts, whatever the operator wants.

Evidence levels (see DL-005):
* Withdrawal fees: Safaricom's published tariff, read 2026-12-01. Measured.
* Agent commission: a secondary source with gaps and arithmetic errors.
  Gaps filled with the next lower band. Low confidence; varied in
  sensitivity analysis.
* Trip fares and SMS cost: assumptions.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

from floatlab.schemas import Locality

FloatArray = npt.NDArray[np.float64]

# Upper bound of each band (KES) -> customer fee for withdrawing at an agent.
# Source: https://www.safaricom.co.ke/personal/m-pesa/mpesa-charges (2026-12-01)
WITHDRAWAL_FEE_BANDS: tuple[tuple[int, int], ...] = (
    (100, 11),
    (2_500, 29),
    (3_500, 52),
    (5_000, 69),
    (7_500, 87),
    (10_000, 115),
    (15_000, 167),
    (20_000, 185),
    (35_000, 197),
    (50_000, 278),
    (250_000, 309),
)

# Upper bound -> agent commission on a cash-out. Source: Streamline Newsroom,
# 3 July 2026 (secondary). Bands it omits take the next lower band's value.
CASH_OUT_COMMISSION_BANDS: tuple[tuple[int, int], ...] = (
    (100, 5),
    (500, 8),
    (1_500, 10),  # 1,001-1,500 omitted in source
    (2_500, 15),
    (5_000, 20),  # 3,501-5,000 omitted in source
    (10_000, 35),  # 7,501-10,000 omitted in source
    (35_000, 50),  # 15,001-35,000 omitted in source
    (50_000, 150),
    (250_000, 200),
)


def _lookup(bands: tuple[tuple[int, int], ...], amount: FloatArray) -> FloatArray:
    uppers = np.array([b[0] for b in bands])
    values = np.array([b[1] for b in bands], dtype=np.float64)
    idx = np.searchsorted(uppers, amount, side="left")
    return values[np.minimum(idx, len(values) - 1)]


def withdrawal_fee(amount: FloatArray) -> FloatArray:
    """Customer fee in KES for each withdrawal amount (amounts below 50 use the first band)."""
    return _lookup(WITHDRAWAL_FEE_BANDS, amount)


def cash_out_commission(amount: FloatArray) -> FloatArray:
    """Agent commission in KES for each withdrawal amount."""
    return _lookup(CASH_OUT_COMMISSION_BANDS, amount)


class EconParams(BaseModel):
    """Costs that are assumptions, varied in sensitivity analysis."""

    model_config = ConfigDict(frozen=True, extra="forbid")

    trip_fare_kes: dict[Locality, float] = Field(
        default_factory=lambda: {
            Locality.URBAN: 100.0,
            Locality.PERI_URBAN: 150.0,
            Locality.RURAL: 300.0,
        },
        description="Round-trip fare to a rebalancing point (boda boda / matatu)",
    )
    sms_cost_kes: float = Field(default=1.0, ge=0, description="Operator cost per alert SMS")


def value_ledger(df: pd.DataFrame, econ: EconParams | None = None) -> pd.DataFrame:
    """Per agent-day costs in KES, from both perspectives.

    Uses ground-truth columns (closures), so it is for evaluating the policy
    in simulation, not something an operator could compute from its logs.
    """
    econ = econ or EconParams()
    fare = df["locality"].map({k.value: v for k, v in econ.trip_fare_kes.items()})
    trip_cost = df["rebalance_trips"] * fare
    alert_cost = df["alert_sent"].astype(float) * econ.sms_cost_kes
    return pd.DataFrame(
        {
            "operator_lost_fees_kes": df["lost_fee_kes"].astype(float),
            "operator_alert_cost_kes": alert_cost,
            "agent_lost_commission_kes": df["lost_commission_kes"].astype(float),
            "agent_trip_cost_kes": trip_cost.astype(float),
        },
        index=df.index,
    )
