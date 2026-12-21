"""The policy under test: when to send a "rebalance now" alert, and what acting on it means.

This is public and pre-registered: it is the product, not the ground truth.
Whether agents follow it, and for how long, is sealed (``TrueParams``).

Until the forecast module exists, the trigger uses each agent's expected
demand for the day (an oracle-style stand-in). DL-006 records this; the
forecast replaces ``expected_cash_out_kes`` later without changing the rest.
"""

from __future__ import annotations

import numpy as np
import numpy.typing as npt
from pydantic import BaseModel, ConfigDict, Field

FloatArray = npt.NDArray[np.float64]
BoolArray = npt.NDArray[np.bool_]


class AlertPolicy(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    risk_multiple: float = Field(
        default=0.4,
        gt=0,
        description="Alert when opening cash < this x expected cash-out value for the day "
        "(or the same for e-float and cash-ins). 0.4 alerts about 1 agent-day in 5 (DL-006)",
    )
    acted_band: float = Field(
        default=0.40,
        gt=0,
        lt=0.5,
        description="An agent acting on an alert rebalances before opening if its cash share "
        "is outside [band, 1 - band]: earlier than its usual habit",
    )
    acted_midday_band: float = Field(
        default=0.25,
        gt=0,
        lt=0.5,
        description="...and tops up before midday or evening if outside this band, "
        "instead of waiting for an emergency",
    )

    def should_alert(
        self,
        cash: FloatArray,
        efloat: FloatArray,
        expected_cash_out_kes: FloatArray,
        expected_cash_in_kes: FloatArray,
    ) -> BoolArray:
        """Which agents get an alert this morning, from their state before opening."""
        short_cash = cash < self.risk_multiple * expected_cash_out_kes
        short_float = efloat < self.risk_multiple * expected_cash_in_kes
        return np.asarray(short_cash | short_float)
