from datetime import timedelta

import pytest
from pydantic import ValidationError

from tests.det_helpers import moving_track, sim_truth
from tilab.detectors.base import run_detectors
from tilab.detectors.drift import DriftConfig, DriftDetector, predicted_displacement
from tilab.geo import destination_point
from tilab.model import Observation


def _drift(pts: list[Observation], rate: float, start: int = 10) -> list[Observation]:
    t0 = pts[start].observed_at
    out = list(pts[:start])
    for o in pts[start:]:
        el = (o.observed_at - t0).total_seconds()
        lat, lon = destination_point(o.lat, o.lon, 45.0, rate * el)
        out.append(o.model_copy(update={"lat": lat, "lon": lon}))
    return out


def test_turn_prediction_is_exact_for_a_constant_rate_turn() -> None:
    # 90 deg turn at 100 m/s over pi*R/2 seconds: chord = R*sqrt(2).
    r = 1000.0
    dt = (3.141592653589793 * r / 2) / 100.0
    e, n = predicted_displacement(100.0, 0.0, 100.0, 90.0, dt)
    assert e == pytest.approx(r, rel=1e-9) and n == pytest.approx(r, rel=1e-9)
    assert predicted_displacement(10.0, 90.0, 10.0, 90.0, 2.0) == pytest.approx((20.0, 0.0))


def test_quiet_on_clean_traffic() -> None:
    assert run_detectors(sim_truth(1), [DriftDetector()]) == []


@pytest.mark.parametrize(
    ("prefix", "rate", "min_speed"), [("aircraft", 3.0, 50.0), ("vessel", 0.5, 2.0)]
)
def test_catches_slow_drift(prefix: str, rate: float, min_speed: float) -> None:
    pts = moving_track(prefix, min_speed=min_speed)
    events = run_detectors(_drift(pts, rate), [DriftDetector()])
    assert len(events) >= 1
    ev = events[0]
    assert ev.rule == "position_drift" and ev.score is not None and ev.score > 6
    latency = (ev.observed_at - pts[10].observed_at).total_seconds()
    assert latency < 200


def test_one_event_per_episode_and_jump_resets() -> None:
    pts = moving_track("aircraft")
    det = DriftDetector(DriftConfig(cooldown_s=10_000))
    assert len(run_detectors(_drift(pts, 10.0), [det])) == 1
    # A 5 km teleport is not a drift: the window resets, nothing is reported.
    jumped = list(pts)
    for i in range(10, len(jumped)):
        lat, lon = destination_point(jumped[i].lat, jumped[i].lon, 90.0, 5000.0)
        jumped[i] = jumped[i].model_copy(update={"lat": lat, "lon": lon})
    assert run_detectors(jumped, [DriftDetector()]) == []


def test_gaps_duplicates_and_missing_velocity_reset() -> None:
    pts = moving_track("aircraft")
    det = DriftDetector()
    assert det.process(pts[0]) == []
    assert det.process(pts[0]) == []  # duplicate
    late = pts[1].model_copy(update={"observed_at": pts[1].observed_at + timedelta(seconds=120)})
    assert det.process(late) == []  # gap > max_dt_s
    no_v = pts[2].model_copy(
        update={"observed_at": late.observed_at + timedelta(seconds=5), "speed_mps": None}
    )
    assert det.process(no_v) == []
    assert det.tick(pts[0].observed_at) == []


def test_state_is_bounded_and_config_strict() -> None:
    det = DriftDetector(DriftConfig(max_tracks=5))
    run_detectors(sim_truth(1), [det])
    assert det.track_count == 5
    with pytest.raises(ValidationError):
        DriftConfig(window=3)  # type: ignore[call-arg]
