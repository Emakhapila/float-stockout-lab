"""Build the agent network: clusters, agents and their fixed traits."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt

from floatlab.schemas import Arm, Locality, SimulationConfig
from floatlab.simulate.world import WorldParams

FloatArray = npt.NDArray[np.float64]
IntArray = npt.NDArray[np.int64]

LOCALITY_ORDER: tuple[Locality, ...] = (Locality.URBAN, Locality.PERI_URBAN, Locality.RURAL)


@dataclass(frozen=True)
class Network:
    """Fixed traits, one array entry per agent (cluster traits are broadcast)."""

    agent_id: list[str]
    cluster_id: list[str]
    cluster_index: IntArray
    locality_code: IntArray  # index into LOCALITY_ORDER
    activity: FloatArray  # expected CICO transactions per day before calendar effects
    cash_out_share: FloatArray
    capital_kes: FloatArray  # cash + e-float, conserved by transactions
    market_weekday: IntArray  # 0=Mon..6=Sun; -1 = no market day (urban)
    arm: list[Arm]

    @property
    def n_agents(self) -> int:
        return len(self.agent_id)

    def locality(self, i: int) -> Locality:
        return LOCALITY_ORDER[int(self.locality_code[i])]


def _lognormal_mean_one(rng: np.random.Generator, sigma: float, size: int) -> FloatArray:
    """Log-normal draws with mean exactly 1 in expectation."""
    return rng.lognormal(mean=-(sigma**2) / 2, sigma=sigma, size=size)


def build_network(
    config: SimulationConfig,
    world: WorldParams,
    rng: np.random.Generator,
    assignment: dict[str, Arm] | None = None,
) -> Network:
    """Draw clusters and agents.

    ``assignment`` maps cluster_id to arm. Clusters not in it are control, so
    the default is a network with no experiment running.
    """
    shares = np.array([config.locality_shares[loc] for loc in LOCALITY_ORDER])
    cluster_loc = rng.choice(len(LOCALITY_ORDER), size=config.n_clusters, p=shares)
    sizes = rng.integers(
        config.agents_per_cluster_min, config.agents_per_cluster_max + 1, size=config.n_clusters
    )
    cluster_effect = _lognormal_mean_one(rng, world.cluster_activity_sigma, config.n_clusters)
    market_day = rng.integers(0, 7, size=config.n_clusters)
    market_day[cluster_loc == 0] = -1  # urban clusters trade every day

    cluster_index = np.repeat(np.arange(config.n_clusters), sizes).astype(np.int64)
    n = int(sizes.sum())
    loc = cluster_loc[cluster_index].astype(np.int64)

    loc_mult = np.array([world.locality_activity[x] for x in LOCALITY_ORDER])[loc]
    raw = loc_mult * cluster_effect[cluster_index]
    raw = raw * _lognormal_mean_one(rng, world.agent_activity_sigma, n)
    activity = raw / raw.mean() * world.mean_cico_per_agent_day  # match CBK mean exactly

    a = world.cash_out_share_mean * world.cash_out_share_concentration
    b = (1 - world.cash_out_share_mean) * world.cash_out_share_concentration
    cash_out_share = rng.beta(a, b, size=n)

    capital_days = world.capital_days_mean * _lognormal_mean_one(rng, world.capital_days_sigma, n)
    capital = capital_days * activity * world.mean_kes_per_txn

    cluster_ids = [f"C{c:03d}" for c in range(config.n_clusters)]
    assignment = assignment or {}
    return Network(
        agent_id=[f"A{i:05d}" for i in range(n)],
        cluster_id=[cluster_ids[c] for c in cluster_index],
        cluster_index=cluster_index,
        locality_code=loc,
        activity=activity,
        cash_out_share=cash_out_share,
        capital_kes=capital,
        market_weekday=market_day[cluster_index].astype(np.int64),
        arm=[assignment.get(cluster_ids[c], Arm.CONTROL) for c in cluster_index],
    )
