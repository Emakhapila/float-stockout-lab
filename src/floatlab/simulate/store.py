"""Versioned, non-destructive storage of simulated panels.

Each run goes to ``<root>/<run_id>/`` where run_id is a hash of everything
that determines the output (config, world params, package version). The
same inputs always map to the same folder, and an existing folder is never
overwritten.
"""

from __future__ import annotations

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import pandas as pd

from floatlab import __version__
from floatlab.schemas import SimulationConfig
from floatlab.simulate.world import WorldParams

DEFAULT_ROOT = Path("data/sim")
PANEL_FILE = "agent_day.parquet"
CLUSTERS_FILE = "clusters.parquet"
MANIFEST_FILE = "manifest.json"


def run_id(config: SimulationConfig, world: WorldParams) -> str:
    payload = {
        "config": config.model_dump(mode="json"),
        "world": world.model_dump(mode="json"),
        "floatlab_version": __version__,
    }
    blob = json.dumps(payload, sort_keys=True, separators=(",", ":")).encode()
    return hashlib.sha256(blob).hexdigest()[:12]


def write_panel(
    df: pd.DataFrame,
    config: SimulationConfig,
    world: WorldParams,
    root: Path = DEFAULT_ROOT,
    clusters: pd.DataFrame | None = None,
) -> Path:
    """Write the panel, optional cluster table and a manifest. Never overwrites a run."""
    folder = root / run_id(config, world)
    if folder.exists():
        raise FileExistsError(f"{folder} already exists; runs are never overwritten")
    folder.mkdir(parents=True)
    df.to_parquet(folder / PANEL_FILE, index=False)
    if clusters is not None:
        clusters.to_parquet(folder / CLUSTERS_FILE, index=False)
    manifest = {
        "run_id": folder.name,
        "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "floatlab_version": __version__,
        "rows": len(df),
        "agents": int(df["agent_id"].nunique()),
        "days": int(df["day"].nunique()),
        "config": config.model_dump(mode="json"),
        "world": world.model_dump(mode="json"),
    }
    (folder / MANIFEST_FILE).write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    return folder


def read_panel(folder: Path) -> pd.DataFrame:
    return pd.read_parquet(folder / PANEL_FILE)


def read_clusters(folder: Path) -> pd.DataFrame:
    return pd.read_parquet(folder / CLUSTERS_FILE)
