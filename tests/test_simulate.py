from datetime import date
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from floatlab.schemas import AgentDay, Arm, SimulationConfig
from floatlab.simulate import calendar
from floatlab.simulate.__main__ import main
from floatlab.simulate.calibration import calibration_report, format_report, must_pass
from floatlab.simulate.engine import COLUMNS, run_simulation
from floatlab.simulate.network import build_network
from floatlab.simulate.store import read_panel, run_id, write_panel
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
