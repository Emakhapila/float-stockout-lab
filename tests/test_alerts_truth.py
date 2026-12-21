"""Alerts, spillover, novelty and the true-effect machinery (DL-006)."""

import numpy as np
import pandas as pd
import pytest

from floatlab.schemas import Arm, SimulationConfig, TrueParams
from floatlab.simulate.alerts import AlertPolicy
from floatlab.simulate.engine import (
    GROUND_TRUTH_COLUMNS,
    NO_RESPONSE,
    _Destinations,
    observable,
    simulate,
)
from floatlab.simulate.truth import true_effects
from floatlab.simulate.world import WorldParams

CFG = SimulationConfig(n_clusters=24, pre_period_days=28, experiment_days=28, seed=11)
STRONG = TrueParams(compliance=0.9, rural_compliance_multiplier=1.0, spillover_share=0.0)


@pytest.fixture(scope="module")
def half() -> dict[str, Arm]:
    ids = simulate(CFG).network.cluster_ids
    return {c: Arm.TREATMENT if k % 2 else Arm.CONTROL for k, c in enumerate(ids)}


def _experiment(df: pd.DataFrame) -> pd.Series:
    start = CFG.start_day + pd.Timedelta(days=CFG.pre_period_days)
    return pd.to_datetime(df["day"]) >= pd.Timestamp(start)


def _rate(df: pd.DataFrame) -> float:
    return float(df["failed_cash_outs"].sum() / df["cash_out_requests"].sum())


# --- Who gets alerts -------------------------------------------------------------


def test_no_assignment_means_no_alerts() -> None:
    panel = simulate(CFG, params=STRONG).panel
    assert not panel["alert_sent"].any()


def test_alerts_only_to_treatment_during_experiment(half: dict[str, Arm]) -> None:
    panel = simulate(CFG, assignment=half, params=STRONG).panel
    alerted = panel[panel["alert_sent"]]
    assert (alerted["arm"] == "treatment").all()
    assert _experiment(alerted).all()
    rate = panel.loc[_experiment(panel) & (panel["arm"] == "treatment"), "alert_sent"].mean()
    assert 0.08 < rate < 0.35  # default policy: roughly one agent-day in five


def test_policy_trigger() -> None:
    policy = AlertPolicy(risk_multiple=0.5)
    cash = np.array([100.0, 1000.0, 1000.0])
    efloat = np.array([1000.0, 1000.0, 100.0])
    expected = np.array([1000.0, 1000.0, 1000.0])
    assert policy.should_alert(cash, efloat, expected, expected).tolist() == [True, False, True]


# --- Common random numbers ---------------------------------------------------------


def test_alerts_never_change_the_pre_period(half: dict[str, Arm]) -> None:
    on = simulate(CFG, assignment=half, params=STRONG).panel
    off = simulate(CFG, assignment=half, params=STRONG, alerts_enabled=False).panel
    pre = ~_experiment(on)
    pd.testing.assert_frame_equal(on[pre], off[pre])


def test_zero_compliance_changes_nothing_but_the_sms(half: dict[str, Arm]) -> None:
    deaf = TrueParams(compliance=0.0, rural_compliance_multiplier=1.0, spillover_share=0.0)
    on = simulate(CFG, assignment=half, params=deaf).panel
    off = simulate(CFG, assignment=half, params=deaf, alerts_enabled=False).panel
    assert on["alert_sent"].any() and not on["alert_acted_on"].any()
    pd.testing.assert_frame_equal(on.drop(columns="alert_sent"), off.drop(columns="alert_sent"))


def test_default_params_are_no_response() -> None:
    assert NO_RESPONSE.compliance == 0 and NO_RESPONSE.spillover_share == 0


# --- Behaviour ------------------------------------------------------------------------


def test_compliant_agents_fail_less(half: dict[str, Arm]) -> None:
    on = simulate(CFG, assignment=half, params=STRONG).panel
    off = simulate(CFG, assignment=half, params=STRONG, alerts_enabled=False).panel
    treated = _experiment(on) & (on["arm"] == "treatment")
    assert _rate(on[treated]) < _rate(off[treated])
    assert on.loc[treated, "rebalance_trips"].sum() > off.loc[treated, "rebalance_trips"].sum()


def test_novelty_fades_compliance(half: dict[str, Arm]) -> None:
    fading = TrueParams(
        compliance=0.9,
        rural_compliance_multiplier=1.0,
        novelty_half_life_days=5,
        novelty_floor=0.1,
        spillover_share=0.0,
    )
    panel = simulate(CFG, assignment=half, params=fading).panel
    alerted = panel[panel["alert_sent"]].copy()
    alerted["week"] = (
        pd.to_datetime(alerted["day"]) - pd.to_datetime(alerted["day"]).min()
    ).dt.days // 7
    acted = alerted.groupby("week")["alert_acted_on"].mean()
    assert acted.iloc[0] > 2 * acted.iloc[-1]


def test_spillover_sends_customers_elsewhere() -> None:
    none = simulate(CFG, params=NO_RESPONSE).panel
    walkers = TrueParams(compliance=0.0, rural_compliance_multiplier=1.0, spillover_share=0.5)
    some = simulate(CFG, params=walkers).panel
    assert none["spillover_cash_outs_received"].sum() == 0
    assert some["spillover_cash_outs_received"].sum() > 0
    # a walked-over customer is a real request at the destination
    assert (some["spillover_cash_outs_received"] <= some["cash_out_requests"]).all()


def test_destinations_respect_geography() -> None:
    world = WorldParams(spillover_radius_km=0.001)
    lonely = SimulationConfig(
        n_clusters=6, agents_per_cluster_min=1, agents_per_cluster_max=1, seed=2
    )
    net = simulate(
        lonely.model_copy(update={"pre_period_days": 28, "experiment_days": 7}), world
    ).network
    dest = _Destinations(net, world)
    assert (dest.draw(np.random.default_rng(0), net.n_agents) == -1).all()

    crowded = simulate(CFG).network
    targets = _Destinations(crowded, WorldParams()).draw(np.random.default_rng(0), crowded.n_agents)
    has_peer = np.bincount(crowded.cluster_index)[crowded.cluster_index] > 1
    assert (targets[has_peer] >= 0).all()
    assert (targets != np.arange(crowded.n_agents)).all()


# --- True effects -------------------------------------------------------------------------


def test_null_world_has_exactly_zero_effect(half: dict[str, Arm]) -> None:
    deaf = TrueParams(compliance=0.0, rural_compliance_multiplier=1.0, spillover_share=0.0)
    te = true_effects(CFG, deaf, half)
    assert te.effect_on_treated == 0 and te.spillover_on_control == 0 and te.rollout_effect == 0
    assert te.acted_share == 0 and te.alert_rate > 0
    assert te.rollout_money.operator_sms_cost_kes > 0
    assert te.rollout_money.agent_extra_trip_cost_kes == 0


def test_true_effects_with_real_response(half: dict[str, Arm]) -> None:
    te = true_effects(CFG, STRONG, half)
    assert te.effect_on_treated < 0 and te.rollout_effect < 0
    assert set(te.rollout_effect_by_locality) <= {"urban", "peri_urban", "rural"}
    assert 0 < te.acted_share <= 1
    money = te.rollout_money
    assert money.operator_net_kes == pytest.approx(
        money.operator_fees_saved_kes - money.operator_sms_cost_kes
    )
    assert money.agent_net_kes == pytest.approx(
        money.agent_commission_saved_kes - money.agent_extra_trip_cost_kes
    )


def test_true_effects_with_no_treated_clusters() -> None:
    te = true_effects(CFG, STRONG, {})
    assert te.alert_rate == 0 and te.acted_share == 0
    assert np.isnan(te.effect_on_treated)  # nothing treated, nothing to estimate


def test_observable_view_hides_ground_truth(half: dict[str, Arm]) -> None:
    panel = simulate(CFG, assignment=half, params=STRONG).panel
    seen = observable(panel)
    assert not set(GROUND_TRUTH_COLUMNS) & set(seen.columns)
    assert {"alert_sent", "rebalance_trips", "failed_cash_outs"} <= set(seen.columns)
    assert len(seen) == len(panel)
