"""Replay detector: a track that retraces another track's *past* path.

A replay attacker records real traffic and re-broadcasts it later under a new
identity. Every step is physically perfect, so physics rules can't see it. But
the positions are copies: real noisy fixes never land on the same spot twice,
so a run of consecutive points that each coincide (within ``match_m``) with
another track's points from minutes ago, in the same order and with a constant
time offset, is a replay.

Recent positions of every track are kept in a coarse grid (cell ~ 0.002 deg,
~200 m) for ``history_s``; each new point is looked up in its own and
neighbouring cells. Stationary objects are skipped: two anchored ships or parked
aircraft can legitimately sit on the same spot.
"""

from __future__ import annotations

import math
from collections import OrderedDict, deque
from dataclasses import dataclass
from datetime import datetime, timedelta

from pydantic import BaseModel, ConfigDict, Field

from tilab.detectors.base import IntegrityEvent, Severity
from tilab.geo import haversine_m
from tilab.model import Observation


class ReplayConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    match_m: float = Field(default=2.0, gt=0)
    min_matches: int = Field(default=3, ge=1)
    min_age_s: float = Field(default=60.0, ge=0)
    history_s: float = Field(default=1800.0, gt=0)
    offset_tol_s: float = Field(default=5.0, ge=0)
    min_speed_mps: float = Field(default=1.0, ge=0)
    max_tracks: int = Field(default=100_000, ge=1)
    severity: Severity = "critical"


@dataclass(frozen=True, slots=True)
class _Fix:
    key: str
    at: datetime
    lat: float
    lon: float


@dataclass(slots=True)
class _Run:
    source: str
    offset_s: float
    count: int
    fired: bool = False


class ReplayDetector:
    """Spatial index of recent fixes (a :class:`Detector`)."""

    name = "replay"
    CELL_DEG = 0.002

    def __init__(self, config: ReplayConfig | None = None) -> None:
        self.config = config or ReplayConfig()
        self._cells: dict[tuple[int, int], list[_Fix]] = {}
        self._order: deque[tuple[datetime, tuple[int, int]]] = deque()
        self._runs: OrderedDict[str, _Run] = OrderedDict()
        self._last: dict[str, datetime] = {}

    def _cell(self, lat: float, lon: float) -> tuple[int, int]:
        return (math.floor(lat / self.CELL_DEG), math.floor(lon / self.CELL_DEG))

    @property
    def indexed_fixes(self) -> int:
        return sum(len(v) for v in self._cells.values())

    def _prune(self, now: datetime) -> None:
        cutoff = now - timedelta(seconds=self.config.history_s)
        while self._order and self._order[0][0] < cutoff:
            _, cell = self._order.popleft()
            fixes = self._cells.get(cell)
            if fixes:
                fixes.pop(0)  # fixes in a cell are appended in time order
                if not fixes:
                    del self._cells[cell]

    def tick(self, now: datetime) -> list[IntegrityEvent]:
        return []

    def _best_match(self, obs: Observation) -> _Fix | None:
        cfg = self.config
        cy, cx = self._cell(obs.lat, obs.lon)
        newest = obs.observed_at - timedelta(seconds=cfg.min_age_s)
        best: tuple[float, _Fix] | None = None
        for dy in (-1, 0, 1):
            for dx in (-1, 0, 1):
                for f in self._cells.get((cy + dy, cx + dx), ()):
                    if f.key == obs.track_key or f.at > newest:
                        continue
                    d = haversine_m(f.lat, f.lon, obs.lat, obs.lon)
                    if d <= cfg.match_m and (best is None or d < best[0]):
                        best = (d, f)
        return None if best is None else best[1]

    def process(self, obs: Observation) -> list[IntegrityEvent]:
        cfg = self.config
        key = obs.track_key
        last = self._last.get(key)
        if last is not None and obs.observed_at <= last:
            return []
        self._last[key] = obs.observed_at
        self._prune(obs.observed_at)
        if (obs.speed_mps or 0.0) < cfg.min_speed_mps:
            return []
        events: list[IntegrityEvent] = []
        match = self._best_match(obs)
        run = self._runs.get(key)
        if match is None:
            if run is not None and not run.fired:
                del self._runs[key]
        else:
            offset = (obs.observed_at - match.at).total_seconds()
            same_run = (
                run is not None
                and run.source == match.key
                and abs(run.offset_s - offset) <= cfg.offset_tol_s
            )
            if not same_run and (run is None or not run.fired):
                run = _Run(match.key, offset, 0)
                self._runs[key] = run
            assert run is not None
            if run.source == match.key and abs(run.offset_s - offset) <= cfg.offset_tol_s:
                run.count += 1
                self._runs.move_to_end(key)
                if run.count >= cfg.min_matches and not run.fired:
                    run.fired = True
                    events.append(
                        IntegrityEvent(
                            "replay_ghost",
                            cfg.severity,
                            key,
                            obs.observed_at,
                            f"Retraces {match.key}'s path from {offset / 60:.1f} min ago "
                            f"({run.count} matching fixes)",
                            {"source_track": match.key, "offset_s": round(offset, 1)},
                            score=float(run.count),
                        )
                    )
            while len(self._runs) > cfg.max_tracks:
                self._runs.popitem(last=False)
        cell = self._cell(obs.lat, obs.lon)
        self._cells.setdefault(cell, []).append(_Fix(key, obs.observed_at, obs.lat, obs.lon))
        self._order.append((obs.observed_at, cell))
        if len(self._last) > cfg.max_tracks:
            for k in list(self._last)[: len(self._last) - cfg.max_tracks]:
                del self._last[k]
        return events
