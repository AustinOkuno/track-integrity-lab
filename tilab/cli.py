"""Command line entry point: ``tilab <command>``."""

from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from pathlib import Path

from tilab.detectors import default_detectors, run_detectors
from tilab.eval.benchmark import BenchmarkConfig, run_benchmark, to_jsonable
from tilab.eval.metrics import evaluate, render_markdown
from tilab.eval.report import render_markdown as render_report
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


def _benchmark_config(args: argparse.Namespace) -> BenchmarkConfig:
    return BenchmarkConfig(
        seeds=tuple(_parse_seeds(args.seeds)),
        duration_s=args.duration,
        include_ml=not args.no_ml,
    )


def _cmd_benchmark(args: argparse.Namespace) -> int:
    res = run_benchmark(_benchmark_config(args))
    cmd = f"tilab benchmark --seeds {args.seeds} --duration {args.duration:g}" + (
        " --no-ml" if args.no_ml else ""
    )
    sys.stdout.write(render_report(res, cmd))
    if args.json:
        Path(args.json).parent.mkdir(parents=True, exist_ok=True)
        Path(args.json).write_text(json.dumps(to_jsonable(res), indent=1, sort_keys=True) + "\n")
    return 0


def _cmd_report(args: argparse.Namespace) -> int:
    res = run_benchmark(_benchmark_config(args))
    cmd = f"tilab report --seeds {args.seeds} --duration {args.duration:g}" + (
        " --no-ml" if args.no_ml else ""
    )
    for path, text in (
        (args.out, render_report(res, cmd)),
        (args.json, json.dumps(to_jsonable(res), indent=1, sort_keys=True) + "\n"),
    ):
        Path(path).parent.mkdir(parents=True, exist_ok=True)
        Path(path).write_text(text, encoding="utf-8")
        sys.stdout.write(f"wrote {path}\n")
    return 0


def _cmd_export_demo(args: argparse.Namespace) -> int:
    """Write the static demo's data file (``site/data/demo.json``)."""
    from tilab.export import export_demo, to_json

    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    text = to_json(export_demo(seed=args.seed, duration_s=args.duration))
    out.write_text(text, encoding="utf-8")
    sys.stdout.write(f"wrote {out} ({len(text.encode()) / 1024:.0f} KiB)\n")
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="tilab", description=__doc__)
    sub = p.add_subparsers(dest="command", required=True)
    ev = sub.add_parser("evaluate", help="inject faults into simulated traffic and score")
    ev.add_argument("--seeds", default="1-3", help="e.g. 1-5 or 1,4,9")
    ev.add_argument("--duration", type=float, default=1800.0, help="simulated seconds per seed")
    ev.add_argument("--messy", action="store_true", help="drops, duplicates, late, outages")
    ev.set_defaults(func=_cmd_evaluate)
    for name, func, help_ in (
        ("benchmark", _cmd_benchmark, "multi-seed benchmark with CIs, printed as Markdown"),
        ("report", _cmd_report, "write docs/RESULTS.md and site/data/results.json"),
    ):
        bp = sub.add_parser(name, help=help_)
        bp.add_argument("--seeds", default="1-10")
        bp.add_argument("--duration", type=float, default=1800.0)
        bp.add_argument("--no-ml", action="store_true", help="skip the IsolationForest baseline")
        bp.set_defaults(func=func)
        if name == "benchmark":
            bp.add_argument("--json", default=None, help="also write results JSON here")
        else:
            bp.add_argument("--out", default="docs/RESULTS.md")
            bp.add_argument("--json", default="site/data/results.json")
    dm = sub.add_parser("export-demo", help="write the static demo page's JSON")
    dm.add_argument("--seed", type=int, default=7)
    dm.add_argument("--duration", type=float, default=1200.0, help="simulated seconds")
    dm.add_argument("--out", default="site/data/demo.json")
    dm.set_defaults(func=_cmd_export_demo)
    return p


def main(argv: Sequence[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    rc: int = args.func(args)
    return rc


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
