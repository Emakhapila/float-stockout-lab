from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest
from pydantic import ValidationError

from floatlab.schemas import AgentDay, Arm, SimulationConfig
from floatlab.simulate import calendar
from floatlab.simulate.__main__ import main
from floatlab.simulate.calibration import calibration_report, format_report, must_pass
from floatlab.simulate.engine import COLUMNS, run_simulation, simulate
from floatlab.simulate.network import build_network
from floatlab.simulate.store import read_clusters, read_panel, run_id, write_panel
from floatlab.simulate.world import WorldParams

SMALL = SimulationConfig(n_clusters=12, pre_period_days=28, experiment_days=7, seed=7)


@pytest.fixture(scope="module")
def full_panel() -> pd.DataFrame:
    """Default network, one full year plus the experiment window (~5 s)."""
    return run_simulation()


@pytest.fixture(scope="module")
def small_panel() -> pd.DataFrame:
    return run_simulation(SMALL)


# --- Calibration against DL-003 --------------------------------------------


def test_default_world_meets_measured_and_stale_targets(full_panel: pd.DataFrame) -> None:
    checks = calibration_report(full_panel)
    assert not must_pass(checks), format_report(checks)
    assert {c.target.name for c in checks} >= {"month_of_year_index_range"}


def test_rural_agents_fail_more_often(full_panel: pd.DataFrame) -> None:
    g = full_panel.groupby("locality")[["failed_cash_outs", "cash_out_requests"]].sum()
    rate = g["failed_cash_outs"] / g["cash_out_requests"]
    assert rate["rural"] > rate["peri_urban"] > rate["urban"]


def test_downtime_is_a_minority_of_failures(full_panel: pd.DataFrame) -> None:
    share = full_panel["failed_cash_outs_downtime"].sum() / full_panel["failed_cash_outs"].sum()
    assert 0.01 < share < 0.30


def test_activity_is_heavy_tailed(full_panel: pd.DataFrame) -> None:
    per_agent = full_panel.groupby("agent_id")["cash_out_requests"].mean()
    assert per_agent.median() < per_agent.mean()


# --- Contracts ---------------------------------------------------------------


def test_columns_and_row_count(small_panel: pd.DataFrame) -> None:
    n_agents = small_panel["agent_id"].nunique()
    assert list(small_panel.columns) == COLUMNS
    assert len(small_panel) == n_agents * 35


def test_sample_rows_satisfy_schema(small_panel: pd.DataFrame) -> None:
    for record in small_panel.sample(200, random_state=0).to_dict("records"):
        AgentDay.model_validate(record)


def test_capital_is_conserved(small_panel: pd.DataFrame) -> None:
    capital = small_panel["opening_cash_kes"] + small_panel["opening_efloat_kes"]
    spread = capital.groupby(small_panel["agent_id"]).agg(lambda s: s.max() - s.min())
    assert spread.max() <= 2  # rounding only


def test_same_seed_same_panel() -> None:
    pd.testing.assert_frame_equal(run_simulation(SMALL), run_simulation(SMALL))


def test_different_seed_different_panel(small_panel: pd.DataFrame) -> None:
    other = run_simulation(SMALL.model_copy(update={"seed": 8}))
    assert not small_panel.equals(other)


# --- Network and calendar ------------------------------------------------------


def test_assignment_applies_to_whole_clusters() -> None:
    net = build_network(SMALL, WorldParams(), np.random.default_rng(0), {"C000": Arm.TREATMENT})
    arms = {(c, a) for c, a in zip(net.cluster_id, net.arm, strict=True)}
    assert ("C000", Arm.TREATMENT) in arms
    assert all(a is Arm.CONTROL for c, a in arms if c != "C000")
    assert net.locality(0).value in {"urban", "peri_urban", "rural"}


def test_mean_activity_matches_target_exactly() -> None:
    net = build_network(SimulationConfig(), WorldParams(), np.random.default_rng(1))
    assert net.activity.mean() == pytest.approx(WorldParams().mean_cico_per_agent_day)


def test_calendar_effects() -> None:
    assert calendar.day_of_month_multiplier(date(2025, 3, 30)) > 1
    assert calendar.day_of_month_multiplier(date(2025, 3, 15)) < 1
    assert calendar.holiday_multiplier(date(2025, 12, 23)) > 1
    assert calendar.is_school_fee_week(date(2025, 1, 6))
    assert not calendar.is_school_fee_week(date(2025, 2, 6))
    assert sum(calendar.DAY_OF_WEEK) / 7 == pytest.approx(1.0, abs=0.01)


# --- Storage and CLI ---------------------------------------------------------------


def test_write_is_versioned_and_never_overwrites(small_panel: pd.DataFrame, tmp_path: Path) -> None:
    folder = write_panel(small_panel, SMALL, WorldParams(), tmp_path)
    assert folder.name == run_id(SMALL, WorldParams())
    pd.testing.assert_frame_equal(read_panel(folder), small_panel)
    with pytest.raises(FileExistsError):
        write_panel(small_panel, SMALL, WorldParams(), tmp_path)


def test_run_id_changes_with_inputs() -> None:
    assert run_id(SMALL, WorldParams()) != run_id(SMALL, WorldParams(capital_days_mean=2.0))


def test_cli_reports_and_writes(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    code = main(["--clusters", "40", "--out", str(tmp_path)])
    out = capsys.readouterr().out
    assert code == 0, out
    assert "baseline_cash_out_failure_rate" in out
    assert any(tmp_path.iterdir())


def test_cli_fails_when_targets_missed(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr("floatlab.simulate.__main__.must_pass", lambda checks: checks[:1])
    assert main(["--clusters", "8", "--no-write"]) == 1
    assert "target(s) missed" in capsys.readouterr().err


def test_undercapitalised_world_misses_failure_target() -> None:
    df = run_simulation(SMALL, WorldParams(capital_days_mean=0.2))
    missed = {c.target.name for c in must_pass(calibration_report(df))}
    assert "baseline_cash_out_failure_rate" in missed


# --- Time of day, trips and money (DL-005) -----------------------------------------


def test_failures_concentrate_in_the_evening(full_panel: pd.DataFrame) -> None:
    share = full_panel["failed_cash_outs_evening"].sum() / full_panel["failed_cash_outs"].sum()
    assert share > WorldParams().period_volume_share[2]


def test_closures_only_happen_on_trip_days(small_panel: pd.DataFrame) -> None:
    no_trip = small_panel[small_panel["rebalance_trips"] == 0]
    assert (no_trip["minutes_closed_for_trips"] == 0).all()
    assert (no_trip["cash_outs_lost_while_closed"] == 0).all()


def test_rural_trips_take_longer(full_panel: pd.DataFrame) -> None:
    trips = full_panel[full_panel["rebalance_trips"] > 0]
    per_trip = (trips["minutes_closed_for_trips"] / trips["rebalance_trips"]).groupby(
        trips["locality"]
    )
    assert per_trip.mean()["rural"] > per_trip.mean()["urban"]


def test_some_days_have_midday_emergency_trips(full_panel: pd.DataFrame) -> None:
    assert (full_panel["rebalance_trips"] >= 2).any()


def test_no_lost_money_without_float_failures_or_closures(full_panel: pd.DataFrame) -> None:
    float_fail = full_panel["failed_cash_outs"] - full_panel["failed_cash_outs_downtime"]
    clean = full_panel[(float_fail == 0) & (full_panel["cash_outs_lost_while_closed"] == 0)]
    assert (clean["lost_fee_kes"] == 0).all() and (clean["lost_commission_kes"] == 0).all()
    assert full_panel["lost_fee_kes"].sum() > full_panel["lost_commission_kes"].sum() > 0


def test_payday_window_has_more_failures(full_panel: pd.DataFrame) -> None:
    payday = pd.Series([calendar.is_payday_window(d) for d in full_panel["day"]])
    g = full_panel.groupby(payday.to_numpy())[["failed_cash_outs", "cash_out_requests"]].sum()
    rate = g["failed_cash_outs"] / g["cash_out_requests"]
    assert rate[True] > rate[False]


# --- Geography -------------------------------------------------------------------------


def test_cluster_table_and_neighbours() -> None:
    result = simulate(SMALL)
    table = result.clusters
    assert len(table) == SMALL.n_clusters
    assert table["n_agents"].sum() == result.panel["agent_id"].nunique()
    assert table[["x_km", "y_km"]].stack().between(0, WorldParams().region_km).all()
    near = result.network.neighbours(radius_km=30)
    for cid, others in near.items():
        assert cid not in others
        assert all(cid in near[o] for o in others)  # symmetric


def test_urban_clusters_are_packed_closer_than_rural() -> None:
    net = simulate(SimulationConfig(seed=3), WorldParams()).network
    xy = net.cluster_xy_km
    dist = np.sqrt(((xy[:, None, :] - xy[None, :, :]) ** 2).sum(-1))
    np.fill_diagonal(dist, np.inf)
    nearest = dist.min(axis=1)
    loc = net.cluster_locality_code
    assert nearest[loc == 0].mean() < nearest[loc == 2].mean()


def test_store_writes_cluster_table(tmp_path: Path) -> None:
    result = simulate(SMALL)
    folder = write_panel(result.panel, SMALL, WorldParams(), tmp_path, result.clusters)
    pd.testing.assert_frame_equal(read_clusters(folder), result.clusters)


def test_world_params_validation() -> None:
    with pytest.raises(ValidationError, match="sum to 1"):
        WorldParams(period_volume_share=(0.5, 0.5, 0.5))
    with pytest.raises(ValidationError, match="align"):
        WorldParams(period_minutes=(240, 240))
    with pytest.raises(ValidationError, match="emergency_threshold"):
        WorldParams(emergency_threshold=0.3)
