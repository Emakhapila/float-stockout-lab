import numpy as np
import pandas as pd
import pytest

from floatlab.schemas import Locality
from floatlab.simulate.economics import (
    EconParams,
    cash_out_commission,
    value_ledger,
    withdrawal_fee,
)


@pytest.mark.parametrize(
    ("amount", "fee"),
    [(50, 11), (100, 11), (101, 29), (2_500, 29), (2_501, 52), (3_236, 52), (250_000, 309)],
)
def test_withdrawal_fee_bands(amount: int, fee: int) -> None:
    assert withdrawal_fee(np.array([amount], dtype=float))[0] == fee


def test_amounts_above_top_band_use_top_fee() -> None:
    assert withdrawal_fee(np.array([400_000.0]))[0] == 309


def test_commission_is_below_fee_and_rises_with_amount() -> None:
    amounts = np.array([80, 400, 2_000, 3_000, 6_000, 12_000, 40_000, 60_000], dtype=float)
    comm = cash_out_commission(amounts)
    assert (comm < withdrawal_fee(amounts)).all()
    assert (np.diff(comm) >= 0).all()


def test_value_ledger() -> None:
    df = pd.DataFrame(
        {
            "locality": ["urban", "rural"],
            "rebalance_trips": [1, 2],
            "alert_sent": [False, True],
            "lost_fee_kes": [52, 0],
            "lost_commission_kes": [20, 0],
        }
    )
    econ = EconParams(sms_cost_kes=2.0)
    ledger = value_ledger(df, econ)
    fares = econ.trip_fare_kes
    assert ledger["agent_trip_cost_kes"].tolist() == [
        fares[Locality.URBAN],
        2 * fares[Locality.RURAL],
    ]
    assert ledger["operator_alert_cost_kes"].tolist() == [0.0, 2.0]
    assert ledger["operator_lost_fees_kes"].tolist() == [52.0, 0.0]
    assert ledger["agent_lost_commission_kes"].tolist() == [20.0, 0.0]
    assert value_ledger(df)["operator_alert_cost_kes"].iloc[1] == EconParams().sms_cost_kes
