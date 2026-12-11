"""Command line entry point: ``tilab <command>``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence

from tilab.detectors import default_detectors, run_detectors
from tilab.eval.metrics import evaluate, render_markdown
from tilab.faults import inject_faults
from tilab.sim import Messiness, SimConfig, simulate


def _parse_seeds(text: str) -> list[int]:
    """``"1-3,7"`` -> ``[1, 2, 3, 7]``."""
    out: list[int] = []
    for part in text.split(","):
        lo, _, hi = part.partition("-")
        out.extend(range(int(lo), int(hi or lo) + 1))
    return out


def _cmd_evaluate(args: argparse.Namespace) -> int:
    results = []
    for seed in _parse_seeds(args.seeds):
        sim = simulate(
            SimConfig(
                seed=seed,
                duration_s=args.duration,
                messiness=Messiness.messy() if args.messy else Messiness(),
            )
        )
        data = inject_faults(sim.observations, seed=seed)
        events = run_detectors(data.observations, default_detectors())
        results.append(evaluate(events, data, detector=f"seed {seed}"))
    sys.stdout.write(render_markdown(results))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tilab", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    ev = sub.add_parser("evaluate", help="inject faults into simulated traffic and score")
    ev.add_argument("--seeds", default="1-3", help="e.g. 1-5 or 1,4,9")
    ev.add_argument("--duration", type=float, default=1800.0, help="simulated seconds per seed")
    ev.add_argument("--messy", action="store_true", help="drops, duplicates, late, outages")
    ev.set_defaults(func=_cmd_evaluate)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    rc: int = args.func(args)
    return rc


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
