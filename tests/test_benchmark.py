import json
from datetime import timedelta
from pathlib import Path

import pytest

from tests.traffic_helpers import T0
from tilab.cli import main
from tilab.detectors.base import IntegrityEvent
from tilab.eval.benchmark import (
    BenchmarkConfig,
    group_alarms,
    label_hits,
    run_benchmark,
    to_jsonable,
)
from tilab.eval.report import render_markdown
from tilab.eval.stats import Interval, bootstrap, ratio
from tilab.faults import FaultLabel


def _ev(t: float, key: str = "aircraft:abc", rule: str = "r") -> IntegrityEvent:
    return IntegrityEvent(rule, "warning", key, T0 + timedelta(seconds=t), "m")


def test_label_hits_latency_and_matching() -> None:
    lb = FaultLabel(
        "position_jump", "aircraft:abc", T0 + timedelta(seconds=100), T0 + timedelta(seconds=200)
    )
    lat, matched = label_hits([_ev(50), _ev(120), _ev(110), _ev(150, "aircraft:x")], [lb], 30.0)
    assert lat == [10.0]
    assert matched == [False, True, True, False]
    lat, _ = label_hits([_ev(80)], [lb], 30.0)
    assert lat == [0.0]  # early within tolerance clamps to 0
    assert label_hits([], [lb], 30.0)[0] == [None]


def test_group_alarms_chains_by_rule_and_track() -> None:
    evs = [_ev(0), _ev(50), _ev(200), _ev(10, rule="other")]
    assert sorted(len(a) for a in group_alarms(evs, 60.0)) == [1, 1, 2]


def test_bootstrap_ci_brackets_the_value_and_is_deterministic() -> None:
    rows = [{"t": float(i % 3), "n": 3.0} for i in range(10)]
    a = bootstrap(rows, ratio("t", "n"), 500, seed=1)
    assert a == bootstrap(rows, ratio("t", "n"), 500, seed=1)
    assert a.low <= a.value <= a.high
    assert ratio("t", "n")([{"t": 0.0, "n": 0.0}]) == 1.0
    assert Interval(0.5, 0.25, 0.75).fmt(2) == "0.50 [0.25, 0.75]"
    with pytest.raises(ValueError):
        bootstrap([], ratio("t", "n"))


@pytest.fixture(scope="module")
def small() -> object:
    return run_benchmark(BenchmarkConfig(seeds=(1, 2), duration_s=900, bootstrap_resamples=200))


def test_small_benchmark_end_to_end(small: object) -> None:
    from tilab.eval.benchmark import BenchmarkResult

    assert isinstance(small, BenchmarkResult)
    assert small.detectors[-1] == "ml" and "rules" in small.detectors
    assert small.summary["recall"].value > 0.9
    assert small.summary_with_ml
    assert set(small.matrix) == set(small.detectors) == set(small.ablation)
    assert small.throughput["all"]["obs_per_s"] > 0
    md = render_markdown(small, "tilab report --seeds 1-2")
    assert "simulated data" in md and "| `drift` |" in md and "Threshold sweeps" in md
    js = to_jsonable(small)
    json.dumps(js)
    assert js["seeds"] == [1, 2]


def test_cli_benchmark_and_report(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    out, js = tmp_path / "R.md", tmp_path / "r.json"
    assert (
        main(["benchmark", "--seeds", "1", "--duration", "600", "--no-ml", "--json", str(js)]) == 0
    )
    assert "## Headline" in capsys.readouterr().out
    assert json.loads(js.read_text())["detectors"][0] == "rules"
    assert (
        main(
            [
                "report",
                "--seeds",
                "1",
                "--duration",
                "600",
                "--no-ml",
                "--out",
                str(out),
                "--json",
                str(js),
            ]
        )
        == 0
    )
    assert "tilab report --seeds 1 --duration 600 --no-ml" in out.read_text()
