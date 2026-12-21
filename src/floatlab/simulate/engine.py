"""Day-by-day float engine with time of day, alerts and spillover.

Each agent holds working capital split between cash and e-float. A cash-out
moves money from cash to e-float; a cash-in does the reverse, so capital is
conserved and stockouts come from imbalance, not from running out of money.

Each day has three periods (morning, midday, evening). Transactions within a
period are served one at a time, vectorised across agents, so a cash-in can
rescue a later cash-out.

Rebalancing:
* Before opening, an agent whose cash share is outside
  [threshold, 1 - threshold] makes a trip with a locality-dependent chance.
* Before midday and evening, only an agent in trouble (outside the tighter
  emergency band) may make a trip, and less often.
* A trip closes the shop for its duration. Customers who arrive meanwhile are
  lost to that agent: they never appear in its logs.

Alerts (DL-006), in treatment clusters during the experiment only:
* Before opening, the policy flags agents at risk of running short today.
* A flagged agent acts with its (sealed) compliance. Acting means
  rebalancing earlier than usual: before opening if moderately off balance,
  and before midday or evening instead of waiting for an emergency.

Spillover (DL-006): a turned-away cash-out customer (float failure or closed
shop) tries one other agent with the (sealed) spillover share, usually in the
same cluster, sometimes in a neighbouring one. The same withdrawal is then
requested there. This is what makes randomising whole clusters necessary.

Randomness comes from separate streams (network, demand, behaviour,
spillover), and every draw has a fixed size, so re-running the same world
with alerts switched off changes behaviour but not demand. That is how
``floatlab.simulate.truth`` measures the true effect.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import numpy.typing as npt
import pandas as pd

from floatlab.schemas import Arm, Locality, SimulationConfig, TrueParams
from floatlab.simulate.alerts import AlertPolicy
from floatlab.simulate.calendar import demand_multiplier, is_payday_window, is_school_fee_week
from floatlab.simulate.economics import cash_out_commission, withdrawal_fee
from floatlab.simulate.network import LOCALITY_ORDER, Network, build_network
from floatlab.simulate.world import WorldParams

COLUMNS = [
    "agent_id",
    "cluster_id",
    "day",
    "locality",
    "arm",
    "opening_efloat_kes",
    "opening_cash_kes",
    "cash_out_requests",
    "cash_out_requested_kes",
    "failed_cash_outs",
    "failed_cash_outs_downtime",
    "failed_cash_outs_evening",
    "cash_in_requests",
    "failed_cash_ins",
    "alert_sent",
    "rebalance_trips",
    "minutes_closed_for_trips",
    "cash_outs_lost_while_closed",
    "lost_fee_kes",
    "lost_commission_kes",
    "alert_acted_on",
    "spillover_cash_outs_received",
]

# Columns an operator could never see in its own logs. The analysis works on
# observable(panel) only; these exist to score it after unsealing (DL-006).
GROUND_TRUTH_COLUMNS = (
    "minutes_closed_for_trips",
    "cash_outs_lost_while_closed",
    "lost_fee_kes",
    "lost_commission_kes",
    "alert_acted_on",
    "spillover_cash_outs_received",
)

EVENING = 2
RURAL_CODE = LOCALITY_ORDER.index(Locality.RURAL)

# Customers do not respond and no alerts are sent: the calibrated baseline world.
NO_RESPONSE = TrueParams(compliance=0.0, rural_compliance_multiplier=1.0, spillover_share=0.0)

FloatLike = float | np.ndarray
IntArray = npt.NDArray[np.int64]


@dataclass(frozen=True)
class SimulationResult:
    panel: pd.DataFrame  # one row per agent-day
    clusters: pd.DataFrame  # one row per cluster
    network: Network


@dataclass(frozen=True)
class Streams:
    """Independent random streams, so switching alerts off leaves demand unchanged."""

    network: np.random.Generator
    demand: np.random.Generator
    behaviour: np.random.Generator
    spill: np.random.Generator

    @classmethod
    def from_seed(cls, seed: int) -> Streams:
        gens = [np.random.default_rng(s) for s in np.random.SeedSequence(seed).spawn(4)]
        return cls(*gens)


def _counts(n: int) -> IntArray:
    return np.zeros(n, dtype=np.int64)


class _Day:
    """Running per-agent totals for one day."""

    def __init__(self, n: int) -> None:
        self.out_req, self.out_fail, self.out_down = _counts(n), _counts(n), _counts(n)
        self.out_evening, self.in_req, self.in_fail = _counts(n), _counts(n), _counts(n)
        self.trips, self.lost_closed, self.spill_in = _counts(n), _counts(n), _counts(n)
        self.out_kes = np.zeros(n)
        self.lost_fee = np.zeros(n)
        self.lost_comm = np.zeros(n)
        self.minutes_closed = np.zeros(n)


class _Destinations:
    """Where each agent's turned-away customers can go: ragged lists as flat arrays."""

    def __init__(self, network: Network, world: WorldParams) -> None:
        by_cluster: dict[int, list[int]] = {}
        for i, c in enumerate(network.cluster_index):
            by_cluster.setdefault(int(c), []).append(i)
        near = network.neighbours(world.spillover_radius_km)
        cidx = {cid: k for k, cid in enumerate(network.cluster_ids)}
        same: list[list[int]] = []
        other: list[list[int]] = []
        for i, c in enumerate(network.cluster_index):
            same.append([j for j in by_cluster[int(c)] if j != i])
            nb = near[network.cluster_ids[int(c)]]
            other.append([j for cid in nb for j in by_cluster.get(cidx[cid], [])])
        self.same = self._flatten(same)
        self.other = self._flatten(other)
        self.cross_share = world.cross_cluster_spill_share

    @staticmethod
    def _flatten(lists: list[list[int]]) -> tuple[IntArray, IntArray, IntArray]:
        counts = np.array([len(x) for x in lists], dtype=np.int64)
        offsets = np.concatenate([[0], np.cumsum(counts)[:-1]]).astype(np.int64)
        flat = np.array([j for x in lists for j in x], dtype=np.int64)
        return flat, offsets, counts

    @staticmethod
    def _pick(lists: tuple[IntArray, IntArray, IntArray], u: np.ndarray) -> IntArray:
        flat, off, cnt = lists
        if len(flat) == 0:
            return np.full(len(cnt), -1, dtype=np.int64)
        idx = off + np.minimum((u * cnt).astype(np.int64), np.maximum(cnt - 1, 0))
        return np.where(cnt > 0, flat[np.minimum(idx, len(flat) - 1)], -1)

    def draw(self, rng: np.random.Generator, n: int) -> IntArray:
        """One destination per agent for this period; -1 if it has nowhere to send anyone.

        Agents with no neighbouring cluster send everyone within their own cluster.
        """
        u_cross, u_pick = rng.random(n), rng.random(n)
        to_other = self._pick(self.other, u_pick)
        to_same = self._pick(self.same, u_pick)
        return np.where((u_cross < self.cross_share) & (to_other >= 0), to_other, to_same)


def simulate_days(
    network: Network,
    days: list[date],
    world: WorldParams,
    streams: Streams,
    *,
    params: TrueParams = NO_RESPONSE,
    policy: AlertPolicy | None = None,
    experiment_start: int | None = None,
    alerts_enabled: bool = True,
) -> pd.DataFrame:
    n = network.n_agents
    capital = network.capital_kes
    ideal_cash = network.cash_out_share  # cash-heavy agents serve more cash-outs
    cash = capital * ideal_cash
    policy = policy or AlertPolicy()
    eligible = np.array([a is Arm.TREATMENT for a in network.arm]) & alerts_enabled
    rural = network.locality_code == RURAL_CODE
    dest = _Destinations(network, world)
    demand, behave, spill = streams.demand, streams.behaviour, streams.spill

    p_trip = np.array([world.rebalance_probability[x] for x in LOCALITY_ORDER])[
        network.locality_code
    ]
    trip_median = np.array([world.trip_minutes[x] for x in LOCALITY_ORDER])[network.locality_code]
    size_mu = np.log(world.mean_kes_per_txn) - world.txn_size_sigma**2 / 2
    r = world.count_dispersion
    shares = np.array(world.period_volume_share)

    def make_trips(band: FloatLike, chance: FloatLike, tot: _Day) -> np.ndarray:
        nonlocal cash
        share = cash / capital
        trip = ((share < band) | (share > 1 - band)) & (behave.random(n) < chance)
        minutes = trip_median * behave.lognormal(0.0, world.trip_minutes_sigma, n)
        cash = np.where(trip, capital * ideal_cash, cash)
        tot.trips += trip
        tot.minutes_closed += np.where(trip, minutes, 0.0)
        return np.where(trip, minutes, 0.0)

    frames: list[dict[str, object]] = []
    for t, day in enumerate(days):
        tot = _Day(n)

        # Demand for the whole day, split across periods
        market = np.where(network.market_weekday == day.weekday(), world.market_day_multiplier, 1)
        mean = network.activity * demand_multiplier(day) * market
        counts = np.minimum(
            demand.negative_binomial(r, r / (r + mean)), world.max_txn_per_agent_day
        )
        per_period = demand.multinomial(counts, shares)
        shift = (world.school_fee_cash_out_shift if is_school_fee_week(day) else 0.0) + (
            world.payday_cash_out_shift if is_payday_window(day) else 0.0
        )
        out_share = np.clip(network.cash_out_share + shift, 0.05, 0.95)
        outage = (
            demand.uniform(0, world.downtime_fraction_max)
            if demand.random() < world.downtime_day_probability
            else 0.0
        )

        # Alerts before opening (always draw, so streams stay aligned)
        in_experiment = experiment_start is not None and t >= experiment_start
        expected_out = mean * out_share * world.mean_kes_per_txn
        expected_in = mean * (1 - out_share) * world.mean_kes_per_txn
        alert = (
            policy.should_alert(cash, capital - cash, expected_out, expected_in)
            & eligible
            & in_experiment
        )
        days_in = t - experiment_start if in_experiment and experiment_start is not None else 0
        compliance = np.where(
            rural, params.compliance_on(days_in, True), params.compliance_on(days_in, False)
        )
        acted = alert & (behave.random(n) < compliance)

        for p, period_minutes in enumerate(world.period_minutes):
            if p == 0:
                closed_min = make_trips(
                    np.where(acted, policy.acted_band, world.rebalance_threshold),
                    np.where(acted, 1.0, p_trip),
                    tot,
                )
                opening_cash = cash.copy()
            else:
                closed_min = make_trips(
                    np.where(acted, policy.acted_midday_band, world.emergency_threshold),
                    np.where(acted, 1.0, p_trip * world.emergency_trip_factor),
                    tot,
                )
            m = per_period[:, p]
            closed_k = np.minimum(np.rint(closed_min / period_minutes * m), m)

            width = int(m.max()) if n else 0
            is_out = demand.random((n, width)) < out_share[:, None]
            amount = np.rint(demand.lognormal(size_mu, world.txn_size_sigma, (n, width)))
            down = demand.random((n, width)) < outage
            walks = spill.random((n, width)) < params.spillover_share
            target = dest.draw(spill, n)
            fee = withdrawal_fee(amount)
            comm = cash_out_commission(amount)
            walked = np.zeros((n, width), dtype=bool)

            for j in range(width):
                active = m > j
                closed = active & (closed_k > j)
                live = active & ~closed
                amt, out_j, d = amount[:, j], is_out[:, j], down[:, j]

                lost = closed & out_j
                tot.lost_closed += lost
                o = live & out_j
                i = live & ~out_j
                tot.out_req += o
                tot.out_kes += np.where(o, amt, 0.0)
                tot.in_req += i
                tot.out_down += o & d

                serve_out = o & ~d & (cash >= amt)
                serve_in = i & ~d & (capital - cash >= amt)
                failed_out = o & ~serve_out
                float_fail = failed_out & ~d
                tot.out_fail += failed_out
                tot.in_fail += i & ~serve_in
                if p == EVENING:
                    tot.out_evening += failed_out
                missed = lost | float_fail
                tot.lost_fee += np.where(missed, fee[:, j], 0.0)
                tot.lost_comm += np.where(missed, comm[:, j], 0.0)
                walked[:, j] = missed & walks[:, j] & (target >= 0)
                cash = cash - np.where(serve_out, amt, 0.0) + np.where(serve_in, amt, 0.0)

            # Customers who walked over try once at their destination, later in the period
            origins, cols = np.nonzero(walked)
            for a, j in zip(origins.tolist(), cols.tolist(), strict=True):
                b = int(target[a])
                amt_aj = amount[a, j]
                tot.out_req[b] += 1
                tot.spill_in[b] += 1
                tot.out_kes[b] += amt_aj
                if cash[b] >= amt_aj:
                    cash[b] -= amt_aj
                    tot.lost_fee[a] -= fee[a, j]  # served elsewhere: operator keeps the fee
                else:
                    tot.out_fail[b] += 1
                    if p == EVENING:
                        tot.out_evening[b] += 1

        frames.append(
            {
                "agent_id": network.agent_id,
                "cluster_id": network.cluster_id,
                "day": [day] * n,
                "locality": [LOCALITY_ORDER[c].value for c in network.locality_code],
                "arm": [a.value for a in network.arm],
                "opening_efloat_kes": np.rint(capital - opening_cash).astype(np.int64),
                "opening_cash_kes": np.rint(opening_cash).astype(np.int64),
                "cash_out_requests": tot.out_req,
                "cash_out_requested_kes": np.rint(tot.out_kes).astype(np.int64),
                "failed_cash_outs": tot.out_fail,
                "failed_cash_outs_downtime": tot.out_down,
                "failed_cash_outs_evening": tot.out_evening,
                "cash_in_requests": tot.in_req,
                "failed_cash_ins": tot.in_fail,
                "alert_sent": alert,
                "rebalance_trips": tot.trips,
                "minutes_closed_for_trips": np.rint(tot.minutes_closed).astype(np.int64),
                "cash_outs_lost_while_closed": tot.lost_closed,
                "lost_fee_kes": np.rint(tot.lost_fee).astype(np.int64),
                "lost_commission_kes": np.rint(tot.lost_comm).astype(np.int64),
                "alert_acted_on": acted,
                "spillover_cash_outs_received": tot.spill_in,
            }
        )

    df = pd.concat([pd.DataFrame(f) for f in frames], ignore_index=True)
    return df[COLUMNS]


def observable(panel: pd.DataFrame) -> pd.DataFrame:
    """What the operator's logs contain: the panel without ground-truth columns."""
    return panel.drop(columns=[c for c in GROUND_TRUTH_COLUMNS if c in panel.columns])


def simulate(
    config: SimulationConfig | None = None,
    world: WorldParams | None = None,
    assignment: dict[str, Arm] | None = None,
    params: TrueParams | None = None,
    policy: AlertPolicy | None = None,
    *,
    alerts_enabled: bool = True,
) -> SimulationResult:
    """Simulate the full panel (pre-period + experiment period) and its clusters.

    Alerts go only to treatment clusters, only from the first experiment day.
    ``params`` defaults to a world where nobody responds and nobody walks over.
    """
    config = config or SimulationConfig()
    world = world or WorldParams()
    streams = Streams.from_seed(config.seed)
    network = build_network(config, world, streams.network, assignment)
    n_days = config.pre_period_days + config.experiment_days
    days = [config.start_day + timedelta(days=k) for k in range(n_days)]
    panel = simulate_days(
        network,
        days,
        world,
        streams,
        params=params or NO_RESPONSE,
        policy=policy,
        experiment_start=config.pre_period_days,
        alerts_enabled=alerts_enabled,
    )
    return SimulationResult(panel=panel, clusters=network.cluster_table(), network=network)


def run_simulation(
    config: SimulationConfig | None = None,
    world: WorldParams | None = None,
    assignment: dict[str, Arm] | None = None,
    params: TrueParams | None = None,
    policy: AlertPolicy | None = None,
) -> pd.DataFrame:
    """Just the agent-day panel."""
    return simulate(config, world, assignment, params, policy).panel
