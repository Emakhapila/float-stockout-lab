"""Command line: ``python -m floatlab.simulate``.

Simulates the default network, prints the calibration report and writes a
versioned run under data/sim/. Exits non-zero if a measured or stale target
is missed.
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from floatlab.schemas import SimulationConfig
from floatlab.simulate.calibration import calibration_report, format_report, must_pass
from floatlab.simulate.engine import simulate
from floatlab.simulate.store import DEFAULT_ROOT, run_id, write_panel
from floatlab.simulate.world import WorldParams


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Simulate the agent-day panel.")
    parser.add_argument("--clusters", type=int, default=SimulationConfig().n_clusters)
    parser.add_argument("--seed", type=int, default=SimulationConfig().seed)
    parser.add_argument("--out", type=Path, default=DEFAULT_ROOT)
    parser.add_argument("--no-write", action="store_true", help="Report only")
    args = parser.parse_args(argv)

    config = SimulationConfig(n_clusters=args.clusters, seed=args.seed)
    world = WorldParams()
    result = simulate(config, world)
    df = result.panel
    checks = calibration_report(df)
    print(f"run {run_id(config, world)}: {len(df):,} agent-days")
    print(format_report(checks))
    if not args.no_write:
        print(f"written to {write_panel(df, config, world, args.out, result.clusters)}")
    failed = must_pass(checks)
    if failed:
        print(f"{len(failed)} target(s) missed", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
