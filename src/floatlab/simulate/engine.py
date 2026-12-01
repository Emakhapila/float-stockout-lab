"""Day-by-day float engine.

Each agent holds working capital split between cash and e-float. A cash-out
moves money from cash to e-float; a cash-in does the reverse, so capital is
conserved and stockouts come from imbalance, not from running out of money.
Transactions within a day are processed one at a time in random order,
vectorised across agents, so a cash-in can rescue a later cash-out.

Before opening, an agent whose cash share is outside
[threshold, 1 - threshold] makes a rebalancing trip with a locality-dependent
probability, restoring its preferred split.
"""

from __future__ import annotations

from datetime import date, timedelta

import numpy as np
import pandas as pd

from floatlab.schemas import Arm, SimulationConfig
from floatlab.simulate.calendar import demand_multiplier, is_school_fee_week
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
    "cash_in_requests",
    "failed_cash_ins",
    "alert_sent",
    "rebalance_trips",
]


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
    efloat = capital - cash

    p_trip = np.array([world.rebalance_probability[x] for x in LOCALITY_ORDER])[
        network.locality_code
    ]
    size_mu = np.log(world.mean_kes_per_txn) - world.txn_size_sigma**2 / 2
    r = world.count_dispersion
    thr = world.rebalance_threshold

    frames: list[dict[str, object]] = []
    for day in days:
        # 1. Rebalance before opening
        share = cash / capital
        needs = (share < thr) | (share > 1 - thr)
        trip = needs & (rng.random(n) < p_trip)
        cash = np.where(trip, capital * ideal_cash, cash)
        efloat = capital - cash
        opening_cash, opening_efloat = cash.copy(), efloat.copy()

        # 2. Demand
        mult = demand_multiplier(day)
        market = np.where(network.market_weekday == day.weekday(), world.market_day_multiplier, 1)
        mean = network.activity * mult * market
        counts = rng.negative_binomial(r, r / (r + mean))
        counts = np.minimum(counts, world.max_txn_per_agent_day)
        out_share = network.cash_out_share + (
            world.school_fee_cash_out_shift if is_school_fee_week(day) else 0.0
        )
        out_share = np.clip(out_share, 0.05, 0.95)
        outage = (
            rng.uniform(0, world.downtime_fraction_max)
            if rng.random() < world.downtime_day_probability
            else 0.0
        )

        # 3. Serve transactions in random order
        width = int(counts.max()) if n else 0
        is_out = rng.random((n, width)) < out_share[:, None]
        amount = np.rint(rng.lognormal(size_mu, world.txn_size_sigma, (n, width)))
        down = rng.random((n, width)) < outage

        out_req = np.zeros(n, dtype=np.int64)
        out_kes = np.zeros(n)
        out_fail = np.zeros(n, dtype=np.int64)
        out_down = np.zeros(n, dtype=np.int64)
        in_req = np.zeros(n, dtype=np.int64)
        in_fail = np.zeros(n, dtype=np.int64)
        for j in range(width):
            active = counts > j
            amt = amount[:, j]
            o = active & is_out[:, j]
            i = active & ~is_out[:, j]
            d = down[:, j]
            out_req += o
            out_kes += np.where(o, amt, 0.0)
            in_req += i
            out_down += o & d
            serve_out = o & ~d & (cash >= amt)
            serve_in = i & ~d & (efloat >= amt)
            out_fail += o & ~serve_out
            in_fail += i & ~serve_in
            moved = np.where(serve_out, amt, 0.0) - np.where(serve_in, amt, 0.0)
            cash = cash - moved
            efloat = efloat + moved

        frames.append(
            {
                "agent_id": network.agent_id,
                "cluster_id": network.cluster_id,
                "day": [day] * n,
                "locality": [LOCALITY_ORDER[c].value for c in network.locality_code],
                "arm": [a.value for a in network.arm],
                "opening_efloat_kes": np.rint(opening_efloat).astype(np.int64),
                "opening_cash_kes": np.rint(opening_cash).astype(np.int64),
                "cash_out_requests": out_req,
                "cash_out_requested_kes": np.rint(out_kes).astype(np.int64),
                "failed_cash_outs": out_fail,
                "failed_cash_outs_downtime": out_down,
                "cash_in_requests": in_req,
                "failed_cash_ins": in_fail,
                "alert_sent": np.zeros(n, dtype=bool),
                "rebalance_trips": trip.astype(np.int64),
            }
        )

    df = pd.concat([pd.DataFrame(f) for f in frames], ignore_index=True)
    return df[COLUMNS]


def run_simulation(
    config: SimulationConfig | None = None,
    world: WorldParams | None = None,
    assignment: dict[str, Arm] | None = None,
) -> pd.DataFrame:
    """Simulate the full panel (pre-period + experiment period)."""
    config = config or SimulationConfig()
    world = world or WorldParams()
    rng = np.random.default_rng(config.seed)
    network = build_network(config, world, rng, assignment)
    n_days = config.pre_period_days + config.experiment_days
    days = [config.start_day + timedelta(days=k) for k in range(n_days)]
    return simulate_days(network, days, world, rng)
