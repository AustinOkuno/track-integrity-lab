"""Round-2 fault injection: subtle faults with honest ground truth."""

from collections import Counter

from tilab.faults import FaultConfig, inject_faults
from tilab.geo import haversine_m
from tilab.model import Observation
from tilab.sim import SimConfig, simulate, truth_by_track

ROUND2_OFF = FaultConfig(
    gradual_drift_rate=0,
    replay_ghosts=0,
    timestamp_skew_rate=0,
    identity_swap_rate=0,
)


def _clean(seed: int = 1) -> list[Observation]:
    return simulate(SimConfig(seed=seed, duration_s=1800)).truth


def test_round1_faults_unchanged_by_round2() -> None:
    clean = _clean()
    base = inject_faults(clean, ROUND2_OFF, seed=3)
    full = inject_faults(clean, FaultConfig(), seed=3)
    r1 = {"position_jump", "duplicate_id", "spoof_cluster", "altitude_spike", "kinematic"}
    assert [lb for lb in base.labels if lb.fault_type in r1] == [
        lb for lb in full.labels if lb.fault_type in r1
    ]


def test_deterministic_and_every_round2_type_present() -> None:
    clean = _clean()
    a = inject_faults(clean, seed=5)
    b = inject_faults(clean, seed=5)
    assert a.labels == b.labels and a.observations == b.observations
    kinds = Counter(lb.fault_type for lb in a.labels)
    for ft in ("gradual_drift", "replay_ghost", "timestamp_skew", "identity_swap"):
        assert kinds[ft] >= 1, ft


def test_each_point_carries_at_most_one_fault() -> None:
    data = inject_faults(_clean(), seed=2)
    keys = [(o.track_key, o.observed_at, o.source) for o in data.observations]
    assert len(keys) - len(set(keys)) < 0.05 * len(keys)  # only clone timestamps collide
    for lb in data.labels:
        if lb.track_key.startswith("source:"):
            continue
        pts = [
            o
            for o in data.observations
            if o.track_key == lb.track_key and lb.start <= o.observed_at <= lb.end
        ]
        assert pts, lb


def test_drift_is_visible_and_bounded() -> None:
    clean = _clean()
    data = inject_faults(clean, FaultConfig(gradual_drift_rate=1.0), seed=1)
    truth = {(o.track_key, o.observed_at): o for o in clean}
    drifts = [lb for lb in data.labels if lb.fault_type == "gradual_drift"]
    assert len(drifts) > 10
    for lb in drifts:
        pts = [
            o
            for o in data.observations
            if o.track_key == lb.track_key
            and lb.start <= o.observed_at <= lb.end
            and data.faulted_points.get((o.track_key, o.observed_at)) == "gradual_drift"
        ]
        offs = [
            haversine_m(
                o.lat,
                o.lon,
                truth[(o.track_key, o.observed_at)].lat,
                truth[(o.track_key, o.observed_at)].lon,
            )
            for o in pts
        ]
        noise = 10.0 if lb.track_key.startswith("aircraft") else 4.0
        assert min(offs) >= 3 * noise - 1e-6
        assert max(offs) <= 15.0 * 300 + 1
        # Speed and heading untouched.
        for o in pts:
            t = truth[(o.track_key, o.observed_at)]
            assert (o.speed_mps, o.heading_deg) == (t.speed_mps, t.heading_deg)


def test_replay_ghost_copies_an_older_path_under_a_valid_new_id() -> None:
    clean = _clean()
    data = inject_faults(clean, FaultConfig(replay_ghosts=3), seed=4)
    ghosts = [lb for lb in data.labels if lb.fault_type == "replay_ghost"]
    assert ghosts
    real = {(round(o.lat, 9), round(o.lon, 9)): o for o in clean}
    for lb in ghosts:
        eid = lb.track_key.split(":")[1]
        assert lb.track_key not in truth_by_track(clean)
        assert len(eid) in (6, 9)
        pts = [o for o in data.observations if o.track_key == lb.track_key]
        for o in pts:
            src = real[(round(o.lat, 9), round(o.lon, 9))]
            assert 600 <= (o.observed_at - src.observed_at).total_seconds() <= 1200


def test_timestamp_skew_moves_time_not_position() -> None:
    clean = _clean()
    data = inject_faults(clean, FaultConfig(timestamp_skew_rate=1.0), seed=6)
    skews = [lb for lb in data.labels if lb.fault_type == "timestamp_skew"]
    assert skews
    by_pos = {(o.track_key, o.lat, o.lon): o for o in clean}
    moved = 0
    for o in data.observations:
        if data.faulted_points.get((o.track_key, o.observed_at)) == "timestamp_skew":
            t = by_pos[(o.track_key, o.lat, o.lon)]
            d = abs((o.observed_at - t.observed_at).total_seconds())
            assert 20 <= d <= 120 and o.received_at == t.received_at
            moved += 1
    assert moved > 20


def test_identity_swap_changes_name_until_track_end() -> None:
    data = inject_faults(_clean(), FaultConfig(identity_swap_rate=0.5), seed=7)
    swaps = [lb for lb in data.labels if lb.fault_type == "identity_swap"]
    assert swaps
    tracks = truth_by_track(data.observations)
    for lb in swaps:
        pts = tracks[lb.track_key]
        before = {o.callsign for o in pts if o.observed_at < lb.start}
        after = {
            o.callsign
            for o in pts
            if o.observed_at >= lb.start
            and data.faulted_points.get((o.track_key, o.observed_at)) == "identity_swap"
        }
        assert len(after) == 1 and not after & before
