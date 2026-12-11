"""Seeded fault injection on clean traffic, with ground-truth labels.

:func:`inject_faults` takes clean observations and returns the faulted stream
plus one :class:`FaultLabel` per injected fault (an interval on one track key,
or on ``source:<name>`` for source dropouts) and a per-observation map of the
observations that were added or modified. Same input + same seed = same output.
"""

from __future__ import annotations

import random
from collections import defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from itertools import pairwise
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

from tilab.geo import destination_point
from tilab.model import EntityKind, Observation

FaultType = Literal[
    "position_jump",
    "duplicate_id",
    "spoof_cluster",
    "altitude_spike",
    "kinematic",
    "source_dropout",
    # Round 2 (see docs/ROADMAP.md): subtle faults the physics rules miss.
    "gradual_drift",
    "replay_ghost",
    "timestamp_skew",
    "identity_swap",
]
FAULT_TYPES: tuple[FaultType, ...] = (
    "position_jump",
    "duplicate_id",
    "spoof_cluster",
    "altitude_spike",
    "kinematic",
    "source_dropout",
    "gradual_drift",
    "replay_ghost",
    "timestamp_skew",
    "identity_swap",
)

Range = tuple[float, float]


class FaultConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)

    position_jump_rate: float = Field(default=0.2, ge=0, le=1)
    """Probability that a given track receives one teleport."""
    altitude_spike_rate: float = Field(default=0.2, ge=0, le=1)
    kinematic_rate: float = Field(default=0.2, ge=0, le=1)
    duplicate_id_rate: float = Field(default=0.1, ge=0, le=1)
    spoof_clusters: int = Field(default=1, ge=0)
    spoof_cluster_size: int = Field(default=4, ge=2)
    spoof_duration_s: float = Field(default=120.0, gt=0)
    spoof_interval_s: float = Field(default=5.0, gt=0)
    source_dropouts: int = Field(default=1, ge=0)
    dropout_duration_s: float = Field(default=300.0, gt=0)

    # Round 2: subtle faults that stay inside physical limits (docs/ROADMAP.md).
    # Each draws from its own RNG stream, so enabling them never changes the
    # round-1 faults of the same seed.
    gradual_drift_rate: float = Field(default=0.15, ge=0, le=1)
    aircraft_drift_mps: Range = (3.0, 15.0)
    vessel_drift_mps: Range = (0.3, 1.5)
    drift_duration_s: float = Field(default=300.0, gt=0)
    aircraft_noise_m: float = Field(default=10.0, ge=0)
    vessel_noise_m: float = Field(default=4.0, ge=0)
    drift_visible_sigmas: float = Field(default=3.0, ge=0)
    """A drift label starts once the offset exceeds this many position-noise
    sigmas: before that the fault is invisible by construction."""
    replay_ghosts: int = Field(default=2, ge=0)
    replay_delay_s: Range = (600.0, 1200.0)
    replay_duration_s: float = Field(default=180.0, gt=0)
    replay_min_points: int = Field(default=10, ge=3)
    timestamp_skew_rate: float = Field(default=0.1, ge=0, le=1)
    timestamp_skew_s: Range = (20.0, 120.0)
    timestamp_skew_duration_s: Range = (120.0, 300.0)
    identity_swap_rate: float = Field(default=0.08, ge=0, le=1)

    aircraft_jump_m: Range = (20_000.0, 80_000.0)
    vessel_jump_m: Range = (3_000.0, 15_000.0)
    altitude_spike_m: Range = (1_500.0, 5_000.0)
    speed_factors: tuple[float, ...] = (0.0, 0.1, 3.0, 4.0)
    aircraft_clone_offset_m: Range = (30_000.0, 100_000.0)
    vessel_clone_offset_m: Range = (5_000.0, 20_000.0)
    duplicate_duration_s: float = Field(default=180.0, gt=0)
    aircraft_kinematic_min_speed_mps: float = Field(default=50.0, ge=0)
    vessel_kinematic_min_speed_mps: float = Field(default=2.0, ge=0)
    """Speed faults only target moving points: scaling a parked aircraft's 0 m/s
    (or an anchored ship's 0.05 m/s) is a no-op that no detector can see."""


@dataclass(frozen=True)
class FaultLabel:
    fault_type: FaultType
    track_key: str
    start: datetime
    end: datetime


@dataclass
class FaultedData:
    observations: list[Observation]
    """Faulted stream, sorted by ``received_at``."""
    labels: list[FaultLabel]
    faulted_points: dict[tuple[str, datetime], FaultType] = field(default_factory=dict)
    """(track_key, observed_at) of every injected or modified observation."""

    def is_clean(self, obs: Observation) -> bool:
        return (obs.track_key, obs.observed_at) not in self.faulted_points


def _shift(o: Observation, bearing: float, dist: float, **extra: object) -> Observation:
    lat, lon = destination_point(o.lat, o.lon, bearing, dist)
    return o.model_copy(update={"lat": lat, "lon": lon, **extra})


def _uniform(rng: random.Random, r: Range) -> float:
    return rng.uniform(r[0], r[1])


def _take(free: list[int]) -> int | None:
    return free.pop() if free else None


def _take_where(free: list[int], ok: Sequence[bool]) -> int | None:
    """Pop the last free index ``i`` with ``ok[i]`` (same order as :func:`_take`)."""
    for pos in range(len(free) - 1, -1, -1):
        if ok[free[pos]]:
            return free.pop(pos)
    return None


def _round2(
    original: dict[str, list[Observation]],
    out: dict[str, list[Observation]],
    pending: list[tuple[FaultType, str, list[Observation]]],
    injected: list[Observation],
    cfg: FaultConfig,
    seed: int,
) -> None:
    """Inject the round-2 faults in place, each on a track no other fault has
    touched: a positive timestamp skew would otherwise hide a later round-1
    teleport (the rules drop points older than the newest one seen), confounding
    both measurements."""
    touched = {key for _, key, _ in pending}

    def free_mask(key: str) -> list[bool]:
        return [a is b for a, b in zip(out[key], original[key], strict=True)]

    def untouched(key: str) -> bool:
        return key not in touched

    keys = [k for k in sorted(out) if len(out[k]) >= 6]

    # Gradual drift: position walks off at a constant rate; speed/heading untouched.
    rng = random.Random(f"{seed}:gradual_drift")
    for key in keys:
        if rng.random() >= cfg.gradual_drift_rate or not untouched(key):
            continue
        pts, ok = out[key], free_mask(key)
        aircraft = pts[0].kind is EntityKind.AIRCRAFT
        rate = _uniform(rng, cfg.aircraft_drift_mps if aircraft else cfg.vessel_drift_mps)
        bearing = rng.uniform(0, 360)
        start = rng.randrange(2, max(3, len(pts) // 2))
        t0 = pts[start].observed_at
        visible = cfg.drift_visible_sigmas * (
            cfg.aircraft_noise_m if aircraft else cfg.vessel_noise_m
        )
        shown: list[Observation] = []
        for i in range(start, len(pts)):
            el = (pts[i].observed_at - t0).total_seconds()
            if el > cfg.drift_duration_s:
                break
            if not ok[i] or el <= 0:
                continue
            pts[i] = _shift(pts[i], bearing, rate * el)
            if rate * el >= visible:
                shown.append(pts[i])
        if shown:
            pending.append(("gradual_drift", key, shown))
            touched.add(key)

    # Replay ghost: a new ID re-broadcasts another track's path from minutes ago.
    rng = random.Random(f"{seed}:replay_ghost")
    if keys:
        t_end = max(o.observed_at for k in keys for o in out[k])
        for g in range(cfg.replay_ghosts):
            delay = timedelta(seconds=_uniform(rng, cfg.replay_delay_s))
            span = timedelta(seconds=cfg.replay_duration_s)
            movers = [
                k
                for k in keys
                if (original[k][0].speed_mps or 0.0) > 2.0
                and original[k][0].observed_at + delay + span <= t_end
                and untouched(k)
            ]
            if not movers:
                break
            # Copy a stretch where the source is moving and present throughout: a
            # "replay" of a parked aircraft or of a track that ends after two
            # points is not observable (LESSONS), and labelling it would
            # understate recall.
            ghost: list[Observation] = []
            for _attempt in range(20):
                src = original[rng.choice(movers)]
                t0 = src[0].observed_at + timedelta(
                    seconds=rng.uniform(
                        0, max(0.0, (t_end - delay - span - src[0].observed_at).total_seconds())
                    )
                )
                window = [o for o in src if t0 <= o.observed_at <= t0 + span]
                if len(window) >= cfg.replay_min_points and all(
                    (o.speed_mps or 0.0) > 2.0 for o in window
                ):
                    break
            else:
                continue
            # The source must stay as recorded: a later skew or drift on it would
            # make the ghost a copy of something the receiver never heard.
            touched.add(src[0].track_key)
            aircraft = src[0].kind is EntityKind.AIRCRAFT
            eid = f"{0xE00000 + g:06x}" if aircraft else str(367_900_000 + g)
            ghost = [
                o.model_copy(
                    update={
                        "entity_id": eid,
                        "observed_at": o.observed_at + delay,
                        "received_at": o.received_at + delay,
                    }
                )
                for o in window
            ]
            if ghost:
                pending.append(("replay_ghost", ghost[0].track_key, ghost))
                injected.extend(ghost)

    # Timestamp skew: observed_at shifted for a window; positions untouched.
    rng = random.Random(f"{seed}:timestamp_skew")
    for key in keys:
        if rng.random() >= cfg.timestamp_skew_rate or not untouched(key):
            continue
        pts, ok = out[key], free_mask(key)
        shift = timedelta(seconds=_uniform(rng, cfg.timestamp_skew_s) * rng.choice((-1.0, 1.0)))
        start = rng.randrange(2, max(3, len(pts) // 2))
        t0 = pts[start].observed_at
        dur = timedelta(seconds=_uniform(rng, cfg.timestamp_skew_duration_s))
        skewed: list[Observation] = []
        for i in range(start, len(pts)):
            if pts[i].observed_at - t0 > dur:
                break
            if ok[i]:
                pts[i] = pts[i].model_copy(update={"observed_at": pts[i].observed_at + shift})
                skewed.append(pts[i])
        if skewed:
            pending.append(("timestamp_skew", key, skewed))
            touched.add(key)

    # Identity swap: from some point on, the track reports another entity's name.
    rng = random.Random(f"{seed}:identity_swap")
    names = {k: original[k][0].callsign for k in keys}
    for key in keys:
        if rng.random() >= cfg.identity_swap_rate or not untouched(key):
            continue
        pts, ok = out[key], free_mask(key)
        others = sorted(
            {
                n
                for k, n in names.items()
                if n and n != names[key] and k.split(":")[0] == key.split(":")[0]
            }
        )
        if not others or names[key] is None:
            continue
        name = rng.choice(others)
        start = rng.randrange(2, len(pts) - 2)
        swapped: list[Observation] = []
        for i in range(start, len(pts)):
            if ok[i]:
                pts[i] = pts[i].model_copy(update={"callsign": name})
                swapped.append(pts[i])
        if swapped:
            pending.append(("identity_swap", key, swapped))
            touched.add(key)


def inject_faults(
    clean: list[Observation], config: FaultConfig | None = None, seed: int = 0
) -> FaultedData:
    cfg = config or FaultConfig()
    rng = random.Random(seed)
    tracks: dict[str, list[Observation]] = defaultdict(list)
    for o in clean:
        tracks[o.track_key].append(o)
    for pts in tracks.values():
        pts.sort(key=lambda o: o.observed_at)

    # Each pending label -> the observations that embody it; labels are finalised
    # after the dropout filter so they only reference surviving observations.
    pending: list[tuple[FaultType, str, list[Observation]]] = []
    out: dict[str, list[Observation]] = {}
    injected: list[Observation] = []

    for key in sorted(tracks):
        pts = list(tracks[key])
        n = len(pts)
        if n < 6:
            out[key] = pts
            continue
        free = list(range(2, n - 2))
        rng.shuffle(free)
        kind = pts[0].kind

        if rng.random() < cfg.position_jump_rate and (i := _take(free)) is not None:
            jr = cfg.aircraft_jump_m if kind is EntityKind.AIRCRAFT else cfg.vessel_jump_m
            pts[i] = _shift(pts[i], rng.uniform(0, 360), _uniform(rng, jr))
            pending.append(("position_jump", key, [pts[i]]))

        if (
            kind is EntityKind.AIRCRAFT
            and rng.random() < cfg.altitude_spike_rate
            and (i := _take(free)) is not None
            and pts[i].altitude_m is not None
        ):
            alt = pts[i].altitude_m
            assert alt is not None
            delta = _uniform(rng, cfg.altitude_spike_m) * rng.choice((-1.0, 1.0))
            if alt + delta < 0:
                delta = -delta
            pts[i] = pts[i].model_copy(update={"altitude_m": alt + delta})
            pending.append(("altitude_spike", key, [pts[i]]))

        min_v = (
            cfg.aircraft_kinematic_min_speed_mps
            if kind is EntityKind.AIRCRAFT
            else cfg.vessel_kinematic_min_speed_mps
        )
        if (
            rng.random() < cfg.kinematic_rate
            and (i := _take_where(free, [(o.speed_mps or 0.0) >= min_v for o in pts])) is not None
        ):
            v = pts[i].speed_mps
            assert v is not None
            pts[i] = pts[i].model_copy(update={"speed_mps": v * rng.choice(cfg.speed_factors)})
            pending.append(("kinematic", key, [pts[i]]))

        out[key] = pts

        if rng.random() < cfg.duplicate_id_rate:
            start = rng.randrange(2, max(3, n // 2))
            t0 = pts[start].observed_at
            window = [
                o
                for o in pts[start:]
                if o.observed_at - t0 <= timedelta(seconds=cfg.duplicate_duration_s)
            ]
            gaps = [(b.observed_at - a.observed_at).total_seconds() for a, b in pairwise(pts)]
            half = timedelta(seconds=max(0.5, sorted(gaps)[len(gaps) // 2] / 2))
            off = (
                cfg.aircraft_clone_offset_m
                if kind is EntityKind.AIRCRAFT
                else cfg.vessel_clone_offset_m
            )
            bearing, dist = rng.uniform(0, 360), _uniform(rng, off)
            clones = [
                _shift(
                    o,
                    bearing,
                    dist,
                    observed_at=o.observed_at + half,
                    received_at=o.received_at + half,
                )
                for o in window
            ]
            pending.append(("duplicate_id", key, clones))
            injected.extend(clones)

    _round2(tracks, out, pending, injected, cfg, seed)
    all_obs: list[Observation] = [o for pts in out.values() for o in pts] + injected

    # Spoof clusters: K fake ids moving together.
    aircraft = [o for o in clean if o.kind is EntityKind.AIRCRAFT] or list(clean)
    if aircraft:
        t_min = min(o.observed_at for o in clean)
        t_max = max(o.observed_at for o in clean)
        span = max(0.0, (t_max - t_min).total_seconds() - cfg.spoof_duration_s)
        for c in range(cfg.spoof_clusters):
            anchor = rng.choice(aircraft)
            kind = anchor.kind
            lat, lon = destination_point(anchor.lat, anchor.lon, rng.uniform(0, 360), 40_000)
            t0 = t_min + timedelta(seconds=rng.uniform(0, span))
            speed = rng.uniform(150, 230) if kind is EntityKind.AIRCRAFT else rng.uniform(5, 9)
            heading = rng.uniform(0, 360)
            steps = int(cfg.spoof_duration_s // cfg.spoof_interval_s)
            for k in range(cfg.spoof_cluster_size):
                eid = (
                    f"{0xF00000 + c * 256 + k:06x}"
                    if kind is EntityKind.AIRCRAFT
                    else (str(999_000_000 + c * 256 + k))
                )
                fakes: list[Observation] = []
                for s in range(steps):
                    t = t0 + timedelta(seconds=s * cfg.spoof_interval_s + rng.uniform(0, 0.5))
                    plat, plon = destination_point(
                        lat, lon, heading, speed * (t - t0).total_seconds()
                    )
                    plat, plon = destination_point(
                        plat, plon, rng.uniform(0, 360), rng.uniform(0, 5)
                    )
                    fakes.append(
                        Observation(
                            source=anchor.source,
                            kind=kind,
                            entity_id=eid,
                            observed_at=t,
                            received_at=t + timedelta(seconds=1),
                            lat=plat,
                            lon=plon,
                            altitude_m=anchor.altitude_m,
                            speed_mps=speed,
                            heading_deg=heading,
                        )
                    )
                pending.append(("spoof_cluster", fakes[0].track_key, fakes))
                all_obs.extend(fakes)

    # Source dropouts: delete everything a source delivered in a window.
    labels: list[FaultLabel] = []
    sources = sorted({o.source for o in clean})
    if clean and sources:
        r_min = min(o.received_at for o in clean)
        r_max = max(o.received_at for o in clean)
        span_s = (r_max - r_min).total_seconds()
        for _ in range(cfg.source_dropouts):
            src = rng.choice(sources)
            lo = 0.25 * span_s
            hi = max(lo, span_s - cfg.dropout_duration_s - 60)
            w_start = r_min + timedelta(seconds=rng.uniform(lo, hi))
            w_end = w_start + timedelta(seconds=cfg.dropout_duration_s)
            all_obs = [
                o for o in all_obs if not (o.source == src and w_start <= o.received_at < w_end)
            ]
            labels.append(FaultLabel("source_dropout", f"source:{src}", w_start, w_end))

    surviving = {(o.track_key, o.observed_at, o.source) for o in all_obs}
    faulted_points: dict[tuple[str, datetime], FaultType] = {}
    for ftype, key, embodied in pending:
        alive = [o for o in embodied if (o.track_key, o.observed_at, o.source) in surviving]
        if not alive:
            continue
        labels.append(FaultLabel(ftype, key, alive[0].observed_at, alive[-1].observed_at))
        for o in alive:
            faulted_points[(o.track_key, o.observed_at)] = ftype

    all_obs.sort(key=lambda o: (o.received_at, o.track_key))
    labels.sort(key=lambda lb: (lb.start, lb.track_key, lb.fault_type))
    return FaultedData(all_obs, labels, faulted_points)
