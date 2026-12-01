"""Build the agent network: clusters, agents and their fixed traits."""

from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import numpy.typing as npt
import pandas as pd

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
    # cluster level
    cluster_ids: list[str]
    cluster_locality_code: IntArray
    cluster_xy_km: FloatArray  # shape (n_clusters, 2)
    cluster_market_weekday: IntArray

    @property
    def n_agents(self) -> int:
        return len(self.agent_id)

    def cluster_table(self) -> pd.DataFrame:
        """One row per cluster: the dimension table saved next to the panel."""
        sizes = np.bincount(self.cluster_index, minlength=len(self.cluster_ids))
        return pd.DataFrame(
            {
                "cluster_id": self.cluster_ids,
                "locality": [LOCALITY_ORDER[c].value for c in self.cluster_locality_code],
                "x_km": self.cluster_xy_km[:, 0],
                "y_km": self.cluster_xy_km[:, 1],
                "market_weekday": self.cluster_market_weekday,
                "n_agents": sizes,
            }
        )

    def neighbours(self, radius_km: float) -> dict[str, list[str]]:
        """Clusters whose centres lie within ``radius_km`` of each other."""
        xy = self.cluster_xy_km
        dist = np.sqrt(((xy[:, None, :] - xy[None, :, :]) ** 2).sum(axis=-1))
        out: dict[str, list[str]] = {}
        for i, cid in enumerate(self.cluster_ids):
            near = np.flatnonzero((dist[i] <= radius_km) & (np.arange(len(xy)) != i))
            out[cid] = [self.cluster_ids[j] for j in near]
        return out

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

    xy = _place_clusters(cluster_loc, world, rng)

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
        cluster_ids=cluster_ids,
        cluster_locality_code=cluster_loc.astype(np.int64),
        cluster_xy_km=xy,
        cluster_market_weekday=market_day.astype(np.int64),
    )


def _place_clusters(
    cluster_loc: IntArray, world: WorldParams, rng: np.random.Generator
) -> FloatArray:
    """Urban clusters sit close to a town, peri-urban further out, rural anywhere."""
    size = world.region_km
    towns = rng.uniform(0.15 * size, 0.85 * size, (world.n_towns, 2))
    home = towns[rng.integers(0, world.n_towns, len(cluster_loc))]
    spread = np.array([world.urban_spread_km, world.peri_urban_spread_km, 0.0])[cluster_loc]
    near_town = home + rng.normal(0, 1, (len(cluster_loc), 2)) * spread[:, None]
    anywhere = rng.uniform(0, size, (len(cluster_loc), 2))
    xy = np.where((cluster_loc == 2)[:, None], anywhere, near_town)
    return np.clip(xy, 0, size)
