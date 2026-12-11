from datetime import timedelta

import pytest
from pydantic import ValidationError

from tests.det_helpers import moving_track, sim_truth
from tilab.detectors.base import run_detectors
from tilab.detectors.replay import ReplayConfig, ReplayDetector
from tilab.model import Observation


def _ghost(pts: list[Observation], delay_s: float, eid: str) -> list[Observation]:
    d = timedelta(seconds=delay_s)
    return [
        o.model_copy(
            update={
                "entity_id": eid,
                "observed_at": o.observed_at + d,
                "received_at": o.received_at + d,
            }
        )
        for o in pts[:40]
    ]


def test_quiet_on_clean_traffic() -> None:
    assert run_detectors(sim_truth(1), [ReplayDetector()]) == []


@pytest.mark.parametrize(
    ("prefix", "eid", "min_speed"), [("aircraft", "e00001", 50.0), ("vessel", "367900001", 2.0)]
)
def test_catches_a_replayed_path(prefix: str, eid: str, min_speed: float) -> None:
    pts = moving_track(prefix, min_speed=min_speed)
    stream = list(sim_truth(1)) + _ghost(pts, 600.0, eid)
    events = run_detectors(stream, [ReplayDetector()])
    assert [e.track_key.split(":")[1] for e in events] == [eid]
    assert events[0].details["source_track"] == pts[0].track_key
    assert events[0].details["offset_s"] == pytest.approx(600.0, abs=1)


def test_recent_copy_and_stationary_objects_are_ignored() -> None:
    pts = moving_track("aircraft")
    # Copied only 30 s later: below min_age_s, so not a replay of the *past*.
    assert run_detectors(pts + _ghost(pts, 30.0, "e00002"), [ReplayDetector()]) == []
    parked = [o.model_copy(update={"speed_mps": 0.0}) for o in pts]
    assert run_detectors(parked + _ghost(parked, 600.0, "e00003"), [ReplayDetector()]) == []


def test_history_is_pruned_and_config_strict() -> None:
    det = ReplayDetector(ReplayConfig(history_s=60.0))
    pts = moving_track("aircraft")
    run_detectors(pts, [det])
    assert det.indexed_fixes <= 15
    assert det.tick(pts[0].observed_at) == []
    assert det.process(pts[0]) == []  # older than the newest: ignored
    with pytest.raises(ValidationError):
        ReplayConfig(match_m=0)
