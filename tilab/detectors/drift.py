"""Dead-reckoning drift monitor: catches positions that slowly walk away from
where the reported velocity says the object went (GNSS spoofing pull-off).

Every report carries a position *and* a velocity (speed + heading). Between two
reports the velocity predicts the displacement; for a constant-rate turn the
exact chord is ``mean_speed * dt * sinc(turn / 2)`` along the mean heading. The
residual ``r = actual - predicted`` (east/north metres) is pure noise on honest
data, but a spoofer who drags the position at ``v_d`` m/s while leaving the
velocity alone adds a constant ``v_d * dt`` to every residual.

Summing residuals over a sliding window makes that bias grow linearly while the
position noise *telescopes* (each fix's error enters once with + and once with
-), so the sum's noise stays ~``sqrt(2) * sigma`` however long the window is:

    S = sum(r_k)  ~  drift_offset  +  (noise_end - noise_start)  +  velocity noise

The test statistic is ``|S| / sigma_S`` with ``sigma_S`` computed from the noise
model (position sigma, speed sigma, heading sigma per step). One event per
episode: the window resets after firing and the track cools down.

Steps that break the model reset the window instead of scoring: gaps longer
than ``max_dt_s`` (path unknown), missing speed/heading, and gross jumps (the
rules engine reports those; this monitor is for what stays under its radar).
"""

from __future__ import annotations

import math
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from tilab.detectors.base import IntegrityEvent, Severity
from tilab.geo import EARTH_RADIUS_M, heading_delta_deg
from tilab.model import EntityKind, Observation


class DriftConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    window_s: float = Field(default=120.0, gt=0)
    min_steps: int = Field(default=4, ge=1)
    max_dt_s: float = Field(default=30.0, gt=0)
    threshold_sigmas: float = Field(default=6.0, gt=0)
    aircraft_pos_sigma_m: float = Field(default=10.0, gt=0)
    vessel_pos_sigma_m: float = Field(default=4.0, gt=0)
    aircraft_speed_sigma_mps: float = Field(default=0.5, ge=0)
    vessel_speed_sigma_mps: float = Field(default=0.1, ge=0)
    aircraft_heading_sigma_deg: float = Field(default=0.5, ge=0)
    vessel_heading_sigma_deg: float = Field(default=2.0, ge=0)
    """AIS true heading is a gyro reading, not course over ground: noisier."""
    aircraft_gross_m: float = Field(default=200.0, gt=0)
    vessel_gross_m: float = Field(default=80.0, gt=0)
    """A single-step residual this large is a jump, not a drift: reset the window.
    Clean steps stay under ~60 m (aircraft) / ~25 m (vessel); a drift adds at most
    15 m/s x 6 s = 90 m per aircraft step. Without this, the snap-back when a
    spoofer lets go was summed into the window and reported a minute later."""
    cooldown_s: float = Field(default=300.0, ge=0)
    max_tracks: int = Field(default=100_000, ge=1)
    severity: Severity = "warning"

    def pos_sigma(self, kind: EntityKind) -> float:
        air = kind is EntityKind.AIRCRAFT
        return self.aircraft_pos_sigma_m if air else self.vessel_pos_sigma_m

    def speed_sigma(self, kind: EntityKind) -> float:
        air = kind is EntityKind.AIRCRAFT
        return self.aircraft_speed_sigma_mps if air else self.vessel_speed_sigma_mps

    def heading_sigma_rad(self, kind: EntityKind) -> float:
        air = kind is EntityKind.AIRCRAFT
        return math.radians(
            self.aircraft_heading_sigma_deg if air else self.vessel_heading_sigma_deg
        )

    def gross(self, kind: EntityKind) -> float:
        return self.aircraft_gross_m if kind is EntityKind.AIRCRAFT else self.vessel_gross_m


@dataclass(slots=True)
class _Step:
    at: datetime
    east: float
    north: float
    var: float
    """Per-axis variance this step's velocity noise adds to the window sum."""


@dataclass(slots=True)
class _Track:
    last: Observation
    steps: deque[_Step] = field(default_factory=deque)
    fired_at: datetime | None = None


def _local_en(a: Observation, b: Observation) -> tuple[float, float]:
    """East/north metres from a to b (equirectangular; exact enough for < 2 km)."""
    lat0 = math.radians((a.lat + b.lat) / 2.0)
    east = math.radians(heading_delta_deg(a.lon, b.lon)) * math.cos(lat0) * EARTH_RADIUS_M
    north = math.radians(b.lat - a.lat) * EARTH_RADIUS_M
    return east, north


def predicted_displacement(
    v0: float, h0: float, v1: float, h1: float, dt: float
) -> tuple[float, float]:
    """East/north displacement for a constant-rate turn from (v0, h0) to (v1, h1)."""
    turn = math.radians(heading_delta_deg(h0, h1))
    mean_h = math.radians(h0) + turn / 2.0
    half = turn / 2.0
    sinc = math.sin(half) / half if abs(half) > 1e-9 else 1.0
    dist = (v0 + v1) / 2.0 * dt * sinc
    return dist * math.sin(mean_h), dist * math.cos(mean_h)


class DriftDetector:
    """Sliding-window dead-reckoning residual test (a :class:`Detector`)."""

    name = "drift"

    def __init__(self, config: DriftConfig | None = None) -> None:
        self.config = config or DriftConfig()
        self._tracks: OrderedDict[str, _Track] = OrderedDict()

    @property
    def track_count(self) -> int:
        return len(self._tracks)

    def tick(self, now: datetime) -> list[IntegrityEvent]:
        return []

    def process(self, obs: Observation) -> list[IntegrityEvent]:
        cfg = self.config
        key = obs.track_key
        st = self._tracks.get(key)
        if st is None:
            self._tracks[key] = _Track(obs)
            while len(self._tracks) > cfg.max_tracks:
                self._tracks.popitem(last=False)
            return []
        prev = st.last
        if obs.observed_at <= prev.observed_at:
            return []  # duplicate or late: never move state backwards
        self._tracks.move_to_end(key)
        st.last = obs
        dt = (obs.observed_at - prev.observed_at).total_seconds()
        if dt > cfg.max_dt_s or None in (
            prev.speed_mps,
            prev.heading_deg,
            obs.speed_mps,
            obs.heading_deg,
        ):
            st.steps.clear()
            return []
        assert prev.speed_mps is not None and prev.heading_deg is not None
        assert obs.speed_mps is not None and obs.heading_deg is not None
        de, dn = _local_en(prev, obs)
        pe, pn = predicted_displacement(
            prev.speed_mps, prev.heading_deg, obs.speed_mps, obs.heading_deg, dt
        )
        re, rn = de - pe, dn - pn
        if math.hypot(re, rn) > cfg.gross(obs.kind):
            st.steps.clear()  # teleport / clone: the rules engine's job
            return []
        v = (prev.speed_mps + obs.speed_mps) / 2.0
        var = (cfg.speed_sigma(obs.kind) * dt) ** 2 / 2.0 + (
            v * dt * cfg.heading_sigma_rad(obs.kind)
        ) ** 2 / 2.0
        st.steps.append(_Step(obs.observed_at, re, rn, var))
        while (obs.observed_at - st.steps[0].at).total_seconds() > cfg.window_s:
            st.steps.popleft()
        if len(st.steps) < cfg.min_steps:
            return []
        if st.fired_at is not None and (obs.observed_at - st.fired_at).total_seconds() < (
            cfg.cooldown_s
        ):
            return []
        se = sum(s.east for s in st.steps)
        sn = sum(s.north for s in st.steps)
        offset = math.hypot(se, sn)
        sigma = math.sqrt(2.0 * cfg.pos_sigma(obs.kind) ** 2 + sum(s.var for s in st.steps))
        # |S| over 2 axes: compare with sigma * sqrt(2) so the threshold is in
        # per-axis sigmas of a 2-D Gaussian (Rayleigh) magnitude.
        score = offset / (sigma * math.sqrt(2.0))
        if score <= cfg.threshold_sigmas:
            return []
        st.fired_at = obs.observed_at
        span = (obs.observed_at - st.steps[0].at).total_seconds()
        st.steps.clear()
        return [
            IntegrityEvent(
                "position_drift",
                cfg.severity,
                key,
                obs.observed_at,
                f"Position drifted {offset:.0f} m from dead reckoning over {span:.0f}s "
                f"({score:.1f} sigma)",
                {
                    "offset_m": round(offset, 1),
                    "window_s": round(span, 1),
                    "drift_mps": round(offset / max(span, 1.0), 2),
                },
                score=score,
            )
        ]
