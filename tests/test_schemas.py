from datetime import date

import pytest
from pydantic import ValidationError

from floatlab.schemas import AgentDay, Arm, Locality, SimulationConfig, TrueParams


def _row(**overrides: object) -> AgentDay:
    base: dict[str, object] = {
        "agent_id": "A0001",
        "cluster_id": "C001",
        "day": date(2025, 3, 31),
        "locality": Locality.RURAL,
        "arm": Arm.TREATMENT,
        "opening_efloat_kes": 40_000,
        "opening_cash_kes": 25_000,
        "cash_out_requests": 20,
        "cash_out_requested_kes": 60_000,
        "failed_cash_outs": 3,
        "failed_cash_outs_downtime": 1,
        "cash_in_requests": 18,
        "failed_cash_ins": 0,
        "failed_cash_outs_evening": 2,
        "alert_sent": True,
        "rebalance_trips": 1,
        "minutes_closed_for_trips": 40,
        "cash_outs_lost_while_closed": 1,
        "lost_fee_kes": 81,
        "lost_commission_kes": 30,
        "alert_acted_on": True,
        "spillover_cash_outs_received": 2,
    }
    base.update(overrides)
    return AgentDay.model_validate(base)


def test_valid_row_and_failure_rate() -> None:
    assert _row().failure_rate == pytest.approx(0.15)


def test_failure_rate_is_none_without_requests() -> None:
    assert (
        _row(
            cash_out_requests=0,
            failed_cash_outs=0,
            failed_cash_outs_downtime=0,
            failed_cash_outs_evening=0,
            spillover_cash_outs_received=0,
        ).failure_rate
        is None
    )


def test_failed_cannot_exceed_requests() -> None:
    with pytest.raises(ValidationError, match="cannot exceed"):
        _row(failed_cash_outs=21)


def test_downtime_failures_are_a_subset() -> None:
    with pytest.raises(ValidationError, match="downtime cannot exceed"):
        _row(failed_cash_outs_downtime=4)


def test_failed_cash_ins_cannot_exceed_requests() -> None:
    with pytest.raises(ValidationError, match="failed_cash_ins"):
        _row(failed_cash_ins=19)


def test_evening_failures_are_a_subset() -> None:
    with pytest.raises(ValidationError, match="evening cannot exceed"):
        _row(failed_cash_outs_evening=4)


def test_closure_needs_a_trip() -> None:
    with pytest.raises(ValidationError, match="requires a rebalancing trip"):
        _row(rebalance_trips=0)


def test_control_never_alerted() -> None:
    with pytest.raises(ValidationError, match="never receive alerts"):
        _row(arm=Arm.CONTROL, alert_sent=True)


def test_negative_money_rejected() -> None:
    with pytest.raises(ValidationError):
        _row(opening_cash_kes=-1)


def test_rows_are_immutable() -> None:
    row = _row()
    with pytest.raises(ValidationError):
        row.failed_cash_outs = 0  # type: ignore[misc]


def test_simulation_config_defaults_valid() -> None:
    cfg = SimulationConfig()
    assert sum(cfg.locality_shares.values()) == pytest.approx(1.0)


def test_simulation_config_rejects_bad_shares() -> None:
    with pytest.raises(ValidationError, match="sum to 1"):
        SimulationConfig(locality_shares={Locality.URBAN: 0.5, Locality.RURAL: 0.4})


def test_simulation_config_rejects_bad_cluster_sizes() -> None:
    with pytest.raises(ValidationError, match="agents_per_cluster_min"):
        SimulationConfig(agents_per_cluster_min=10, agents_per_cluster_max=5)


def test_true_params_bounds() -> None:
    with pytest.raises(ValidationError):
        TrueParams(compliance=1.5, rural_compliance_multiplier=1.0, spillover_share=0.1)


def test_novelty_floor_needs_half_life() -> None:
    with pytest.raises(ValidationError, match="novelty_floor"):
        TrueParams(
            compliance=0.5, rural_compliance_multiplier=1.0, spillover_share=0.1, novelty_floor=0.5
        )


def test_compliance_fades_to_floor_and_is_capped() -> None:
    p = TrueParams(
        compliance=0.8,
        rural_compliance_multiplier=1.5,
        novelty_half_life_days=10,
        novelty_floor=0.5,
        spillover_share=0.0,
    )
    assert p.compliance_on(0, rural=False) == pytest.approx(0.8)
    assert p.compliance_on(10, rural=False) == pytest.approx(0.8 * 0.75)
    assert p.compliance_on(10_000, rural=False) == pytest.approx(0.4)
    assert p.compliance_on(0, rural=True) == 1.0  # 1.2 capped


def test_acted_on_requires_alert() -> None:
    with pytest.raises(ValidationError, match="requires alert_sent"):
        _row(alert_sent=False, alert_acted_on=True)


def test_spillover_received_within_requests() -> None:
    with pytest.raises(ValidationError, match="spillover_cash_outs_received"):
        _row(spillover_cash_outs_received=99)
