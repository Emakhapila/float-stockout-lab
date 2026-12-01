import pytest
from pydantic import ValidationError

from floatlab.simulate.targets import TARGETS, Evidence, Target, get


def test_names_are_unique() -> None:
    names = [t.name for t in TARGETS]
    assert len(names) == len(set(names))


def test_every_target_has_a_source() -> None:
    assert all(t.source for t in TARGETS)


def test_value_outside_band_rejected() -> None:
    with pytest.raises(ValidationError, match="within"):
        Target(name="x", value=5, low=0, high=1, unit="u", evidence=Evidence.ASSUMPTION, source="s")


def test_measured_targets_are_internally_consistent() -> None:
    # value per agent-day should roughly equal transactions x value per transaction
    implied = get("cico_txn_per_agent_day").value * get("kes_per_cico_txn").value
    assert get("kes_per_agent_day").contains(implied)


def test_contains_and_lookup() -> None:
    target = get("baseline_cash_out_failure_rate")
    assert target.contains(0.03) and not target.contains(0.10)
    with pytest.raises(KeyError):
        get("does_not_exist")


def test_measured_targets_match_cbk_csv() -> None:
    """Recompute the CBK-derived targets from the committed data."""
    import calendar
    from pathlib import Path

    import pandas as pd

    csv = Path(__file__).parents[1] / "docs" / "calibration" / "cbk_mobile_payments.csv"
    df = pd.read_csv(csv)
    df["days"] = [calendar.monthrange(int(m[:4]), int(m[5:]))[1] for m in df["month"]]
    last12 = df[df["month"] >= "2025-10"]
    txn = last12["agent_cico_transactions_millions"] * 1e6
    value = last12["agent_cico_value_kes_billions"] * 1e9
    per_agent_day = (txn / last12["active_agents"] / last12["days"]).mean()
    per_txn = (value / txn).mean()
    assert per_agent_day == pytest.approx(get("cico_txn_per_agent_day").value, abs=0.05)
    assert per_txn == pytest.approx(get("kes_per_cico_txn").value, abs=1.0)

    daily = df["agent_cico_transactions_millions"] / df["days"]
    by_month = daily.groupby(df["month"].str[5:]).mean()
    index_range = (by_month / by_month.mean() - 1).abs().max()
    assert get("month_of_year_index_range").contains(index_range)
