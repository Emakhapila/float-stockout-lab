"""The true effect of alerts, measured by re-running the same world (DL-006).

Because demand and behaviour use separate random streams, switching alerts
off changes only what agents do, not which customers arrive. Comparing the
two runs gives the true effect for every agent-day, with no sampling noise
from demand. Three estimands matter, and they differ:

* **effect on treated clusters**: what the experiment is designed to estimate;
* **spillover onto control clusters**: the bias cluster randomisation limits;
* **rollout effect**: alerts for every agent, the decision the memo is about.

This module uses ground-truth columns and sealed parameters. It is for
scoring the analysis after unsealing, never for doing the analysis.
"""

from __future__ import annotations

import pandas as pd
from pydantic import BaseModel, ConfigDict

from floatlab.schemas import Arm, SimulationConfig, TrueParams
from floatlab.simulate.alerts import AlertPolicy
from floatlab.simulate.economics import EconParams, value_ledger
from floatlab.simulate.engine import simulate
from floatlab.simulate.world import WorldParams


class MoneyPerAgentWeek(BaseModel):
    model_config = ConfigDict(frozen=True)

    operator_fees_saved_kes: float
    operator_sms_cost_kes: float
    agent_commission_saved_kes: float
    agent_extra_trip_cost_kes: float

    @property
    def operator_net_kes(self) -> float:
        return self.operator_fees_saved_kes - self.operator_sms_cost_kes

    @property
    def agent_net_kes(self) -> float:
        return self.agent_commission_saved_kes - self.agent_extra_trip_cost_kes


class TrueEffects(BaseModel):
    model_config = ConfigDict(frozen=True)

    effect_on_treated: float  # relative change in cash-out failure rate
    spillover_on_control: float
    rollout_effect: float
    rollout_effect_by_locality: dict[str, float]
    alert_rate: float  # share of treated agent-days with an alert
    acted_share: float  # share of alerts acted on
    rollout_money: MoneyPerAgentWeek


def _window(df: pd.DataFrame, config: SimulationConfig) -> pd.DataFrame:
    start = config.start_day + pd.Timedelta(days=config.pre_period_days)
    return df[pd.to_datetime(df["day"]) >= pd.Timestamp(start)]


def _rate(df: pd.DataFrame) -> float:
    """Cash-out failure rate; NaN when there is nothing to compare (e.g. no treated clusters)."""
    requests = df["cash_out_requests"].sum()
    return float(df["failed_cash_outs"].sum() / requests) if requests else float("nan")


def _relative(with_alerts: pd.DataFrame, without: pd.DataFrame) -> float:
    return _rate(with_alerts) / _rate(without) - 1.0


def _money(with_alerts: pd.DataFrame, without: pd.DataFrame, econ: EconParams) -> MoneyPerAgentWeek:
    a, b = value_ledger(with_alerts, econ).sum(), value_ledger(without, econ).sum()
    weeks = len(with_alerts) / 7
    return MoneyPerAgentWeek(
        operator_fees_saved_kes=float(b["operator_lost_fees_kes"] - a["operator_lost_fees_kes"])
        / weeks,
        operator_sms_cost_kes=float(a["operator_alert_cost_kes"]) / weeks,
        agent_commission_saved_kes=float(
            b["agent_lost_commission_kes"] - a["agent_lost_commission_kes"]
        )
        / weeks,
        agent_extra_trip_cost_kes=float(a["agent_trip_cost_kes"] - b["agent_trip_cost_kes"])
        / weeks,
    )


def true_effects(
    config: SimulationConfig,
    params: TrueParams,
    assignment: dict[str, Arm],
    world: WorldParams | None = None,
    policy: AlertPolicy | None = None,
    econ: EconParams | None = None,
) -> TrueEffects:
    """Run the world three times (as assigned, alerts off, everyone alerted) and compare."""
    world = world or WorldParams()
    econ = econ or EconParams()
    actual = simulate(config, world, assignment, params, policy)
    off = _window(
        simulate(config, world, assignment, params, policy, alerts_enabled=False).panel, config
    )
    everyone = {cid: Arm.TREATMENT for cid in actual.network.cluster_ids}
    rollout = _window(simulate(config, world, everyone, params, policy).panel, config)
    on = _window(actual.panel, config)

    treated = on["arm"] == Arm.TREATMENT.value
    by_loc = {
        loc: _relative(rollout[rollout["locality"] == loc], off[off["locality"] == loc])
        for loc in sorted(on["locality"].unique())
    }
    sent = int(on.loc[treated, "alert_sent"].sum())
    return TrueEffects(
        effect_on_treated=_relative(on[treated], off[treated]),
        spillover_on_control=_relative(on[~treated], off[~treated]),
        rollout_effect=_relative(rollout, off),
        rollout_effect_by_locality=by_loc,
        alert_rate=float(on.loc[treated, "alert_sent"].mean()) if treated.any() else 0.0,
        acted_share=float(on.loc[treated, "alert_acted_on"].sum() / sent) if sent else 0.0,
        rollout_money=_money(rollout, off, econ),
    )
