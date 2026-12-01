"""Day-by-day float engine with time of day.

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
  lost: they never appear in the operator's logs (ground-truth columns only).
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import date, timedelta

import numpy as np
import numpy.typing as npt
import pandas as pd

from floatlab.schemas import Arm, SimulationConfig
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
]

EVENING = 2


@dataclass(frozen=True)
class SimulationResult:
    panel: pd.DataFrame  # one row per agent-day
    clusters: pd.DataFrame  # one row per cluster
    network: Network


FloatLike = float | np.ndarray


def _counts(n: int) -> npt.NDArray[np.int64]:
    return np.zeros(n, dtype=np.int64)


class _Day:
    """Running per-agent totals for one day."""

    def __init__(self, n: int) -> None:
        self.out_req, self.out_fail, self.out_down = _counts(n), _counts(n), _counts(n)
        self.out_evening, self.in_req, self.in_fail = _counts(n), _counts(n), _counts(n)
        self.trips, self.lost_closed = _counts(n), _counts(n)
        self.out_kes = np.zeros(n)
        self.lost_fee = np.zeros(n)
        self.lost_comm = np.zeros(n)
        self.minutes_closed = np.zeros(n)


def simulate_days(
    network: Network,
    days: list[date],
    world: WorldParams,
    rng: np.random.Generator,
) -> pd.DataFrame:
    n = network.n_agents
    capital = network.capital_kes
    ideal_cash = network.cash_out_share  # cash-heavy agents serve more cash-outs
    cash = capital * ideal_cash

    p_trip = np.array([world.rebalance_probability[x] for x in LOCALITY_ORDER])[
        network.locality_code
    ]
    trip_median = np.array([world.trip_minutes[x] for x in LOCALITY_ORDER])[network.locality_code]
    size_mu = np.log(world.mean_kes_per_txn) - world.txn_size_sigma**2 / 2
    r = world.count_dispersion
    shares = np.array(world.period_volume_share)

    def make_trips(band: float, chance: FloatLike, tot: _Day) -> np.ndarray:
        nonlocal cash
        share = cash / capital
        trip = ((share < band) | (share > 1 - band)) & (rng.random(n) < chance)
        minutes = trip_median * rng.lognormal(0.0, world.trip_minutes_sigma, n)
        cash = np.where(trip, capital * ideal_cash, cash)
        tot.trips += trip
        tot.minutes_closed += np.where(trip, minutes, 0.0)
        return np.where(trip, minutes, 0.0)

    frames: list[dict[str, object]] = []
    for day in days:
        tot = _Day(n)

        # Demand for the whole day, split across periods
        market = np.where(network.market_weekday == day.weekday(), world.market_day_multiplier, 1)
        mean = network.activity * demand_multiplier(day) * market
        counts = np.minimum(rng.negative_binomial(r, r / (r + mean)), world.max_txn_per_agent_day)
        per_period = rng.multinomial(counts, shares)
        shift = (world.school_fee_cash_out_shift if is_school_fee_week(day) else 0.0) + (
            world.payday_cash_out_shift if is_payday_window(day) else 0.0
        )
        out_share = np.clip(network.cash_out_share + shift, 0.05, 0.95)
        outage = (
            rng.uniform(0, world.downtime_fraction_max)
            if rng.random() < world.downtime_day_probability
            else 0.0
        )

        for p, period_minutes in enumerate(world.period_minutes):
            if p == 0:
                closed_min = make_trips(world.rebalance_threshold, p_trip, tot)
                opening_cash = cash.copy()
            else:
                closed_min = make_trips(
                    world.emergency_threshold, p_trip * world.emergency_trip_factor, tot
                )
            m = per_period[:, p]
            closed_k = np.minimum(np.rint(closed_min / period_minutes * m), m)

            width = int(m.max()) if n else 0
            is_out = rng.random((n, width)) < out_share[:, None]
            amount = np.rint(rng.lognormal(size_mu, world.txn_size_sigma, (n, width)))
            down = rng.random((n, width)) < outage
            fee = withdrawal_fee(amount)
            comm = cash_out_commission(amount)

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
                cash = cash - np.where(serve_out, amt, 0.0) + np.where(serve_in, amt, 0.0)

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
                "alert_sent": np.zeros(n, dtype=bool),
                "rebalance_trips": tot.trips,
                "minutes_closed_for_trips": np.rint(tot.minutes_closed).astype(np.int64),
                "cash_outs_lost_while_closed": tot.lost_closed,
                "lost_fee_kes": np.rint(tot.lost_fee).astype(np.int64),
                "lost_commission_kes": np.rint(tot.lost_comm).astype(np.int64),
            }
        )

    df = pd.concat([pd.DataFrame(f) for f in frames], ignore_index=True)
    return df[COLUMNS]


def simulate(
    config: SimulationConfig | None = None,
    world: WorldParams | None = None,
    assignment: dict[str, Arm] | None = None,
) -> SimulationResult:
    """Simulate the full panel (pre-period + experiment period) and its clusters."""
    config = config or SimulationConfig()
    world = world or WorldParams()
    rng = np.random.default_rng(config.seed)
    network = build_network(config, world, rng, assignment)
    n_days = config.pre_period_days + config.experiment_days
    days = [config.start_day + timedelta(days=k) for k in range(n_days)]
    panel = simulate_days(network, days, world, rng)
    return SimulationResult(panel=panel, clusters=network.cluster_table(), network=network)


def run_simulation(
    config: SimulationConfig | None = None,
    world: WorldParams | None = None,
    assignment: dict[str, Arm] | None = None,
) -> pd.DataFrame:
    """Just the agent-day panel."""
    return simulate(config, world, assignment).panel
