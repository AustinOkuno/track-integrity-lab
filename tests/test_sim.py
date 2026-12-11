from datetime import timedelta

from tilab.detectors import default_detectors, run_detectors
from tilab.geo import haversine_m
from tilab.model import EntityKind
from tilab.sim import Messiness, SimConfig, simulate, truth_by_track


def test_same_seed_same_output_and_seeds_differ() -> None:
    a = simulate(SimConfig(seed=5, duration_s=300))
    b = simulate(SimConfig(seed=5, duration_s=300))
    c = simulate(SimConfig(seed=6, duration_s=300))
    assert a.observations == b.observations
    assert a.observations != c.observations


def test_both_kinds_and_sources_present_and_sorted() -> None:
    r = simulate(SimConfig(seed=1, duration_s=300))
    assert {o.kind for o in r.observations} == {EntityKind.AIRCRAFT, EntityKind.VESSEL}
    assert {o.source for o in r.observations} == {"adsb", "ais"}
    times = [o.received_at for o in r.observations]
    assert times == sorted(times)
    assert all(o.received_at >= o.observed_at for o in r.observations)
    assert r.observations == r.truth  # no messiness by default


def test_aircraft_cadence_and_speed_are_physical() -> None:
    r = simulate(SimConfig(seed=2, duration_s=600))
    for key, pts in truth_by_track(r.truth).items():
        for a, b in zip(pts, pts[1:], strict=False):
            dt = (b.observed_at - a.observed_at).total_seconds()
            assert dt > 0
            if key.startswith("aircraft:"):
                assert dt <= 7
                assert haversine_m(a.lat, a.lon, b.lat, b.lon) / dt < 350


def test_messiness_drops_duplicates_and_outages() -> None:
    clean = simulate(SimConfig(seed=3, duration_s=900))
    messy = simulate(SimConfig(seed=3, duration_s=900, messiness=Messiness.messy()))
    assert messy.truth == clean.truth
    assert len(messy.outages) == 2
    assert messy.stats["dropped"] > 0 and messy.stats["duplicated"] > 0
    assert messy.stats["delivered"] == len(messy.observations)
    for w in messy.outages:
        # Only messages delivered late (delayed into the window) survive an outage.
        inside = [
            o
            for o in messy.observations
            if o.source == w.source and w.start <= o.received_at < w.end
        ]
        assert all(o.latency_s > 4 for o in inside)
    end = messy.truth[0].observed_at + timedelta(seconds=900 + 30)
    assert all(o.received_at < end for o in messy.observations)


def test_rules_raise_no_alarm_on_clean_noisy_traffic() -> None:
    """Position noise alone must not trip the kinematic rule (docs/LESSONS.md)."""
    for seed in (1, 2, 3):
        r = simulate(SimConfig(seed=seed))
        assert run_detectors(r.truth, default_detectors()) == []
