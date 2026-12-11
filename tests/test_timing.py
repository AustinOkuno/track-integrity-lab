from datetime import timedelta

import pytest
from pydantic import ValidationError

from tests.det_helpers import sim_truth
from tilab.detectors.base import run_detectors
from tilab.detectors.timing import TimingConfig, TimingDetector
from tilab.model import Observation
from tilab.sim import Messiness, SimConfig, simulate


def _skew(stream: tuple[Observation, ...], key: str, shift_s: float) -> list[Observation]:
    pts = [o for o in stream if o.track_key == key]
    t0, t1 = pts[20].observed_at, pts[20].observed_at + timedelta(seconds=200)
    d = timedelta(seconds=shift_s)
    return [
        o.model_copy(update={"observed_at": o.observed_at + d})
        if o.track_key == key and t0 <= o.observed_at <= t1
        else o
        for o in stream
    ]


def test_quiet_on_clean_and_messy_delivery() -> None:
    assert run_detectors(sim_truth(1), [TimingDetector()]) == []
    for seed in (1, 2, 3):
        messy = simulate(SimConfig(seed=seed, duration_s=1200, messiness=Messiness.messy()))
        assert run_detectors(messy.observations, [TimingDetector()]) == []


def test_negative_skew_builds_a_run() -> None:
    stream = sim_truth(1)
    key = next(o.track_key for o in stream if o.kind.value == "aircraft")
    events = run_detectors(_skew(stream, key, -60.0), [TimingDetector()])
    assert {(e.rule, e.track_key) for e in events} == {("timestamp_skew", key)}
    assert events[0].score == pytest.approx(60, abs=2)


def test_positive_skew_is_a_future_timestamp() -> None:
    stream = sim_truth(1)
    key = next(o.track_key for o in stream if o.kind.value == "vessel")
    rules = {e.rule for e in run_detectors(_skew(stream, key, 45.0), [TimingDetector()])}
    assert "future_timestamp" in rules


def test_duplicates_bounds_and_config() -> None:
    det = TimingDetector(TimingConfig(max_tracks=3))
    stream = sim_truth(1)
    run_detectors(stream, [det])
    baseline = det.baseline("adsb")
    assert baseline is not None and 0 < baseline[0] < 1.5
    assert det.baseline("nope") is None
    assert det.process(stream[-1]) == []  # exact duplicate
    assert det.tick(stream[0].observed_at) == []
    with pytest.raises(ValidationError):
        TimingConfig(min_run=0)
