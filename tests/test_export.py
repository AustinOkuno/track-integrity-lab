"""Demo export. After changing detectors, faults or the simulator, regenerate the
committed file with ``tilab export-demo`` (the last test fails until you do)."""

import json
from pathlib import Path
from typing import Any

import pytest

from tilab.export import export_demo, to_json

COMMITTED = Path(__file__).resolve().parents[1] / "site" / "data" / "demo.json"


@pytest.fixture(scope="module")
def payload() -> dict[str, Any]:
    return export_demo()


def test_schema_and_determinism(payload: dict[str, Any]) -> None:
    assert set(payload) == {"meta", "tracks", "labels", "events", "metrics", "fault_types", "rules"}
    assert to_json(payload) == to_json(export_demo())
    labels = payload["labels"]
    events = payload["events"]
    assert isinstance(labels, list) and isinstance(events, list)
    assert {lb["fault_type"] for lb in labels} == set(payload["fault_types"])
    for ev in events:
        assert ev["matched"] == bool(ev["label_ids"])
    detected = {i for ev in events for i in ev["label_ids"]}
    assert {lb["id"] for lb in labels if lb["detected"]} == detected


def test_faulted_points_survive_thinning() -> None:
    small = export_demo(max_points=2000)
    full = export_demo()

    def faulted(p: dict[str, Any]) -> int:
        return sum(1 for t in p["tracks"] for pt in t["points"] if pt[3])

    assert faulted(small) == faulted(full) > 0
    assert sum(len(t["points"]) for t in small["tracks"]) < 4000


def test_committed_demo_matches_the_code(payload: dict[str, Any]) -> None:
    text = to_json(payload)
    assert len(text.encode()) < 1_500_000
    assert json.loads(COMMITTED.read_text()) == json.loads(text), "run `tilab export-demo`"
