"""Timing detector: timestamps that disagree with when the message arrived.

``received_at - observed_at`` (latency) is set by the receiver chain and is
stable per source: 0.1-1 s for a local ADS-B receiver, a few seconds for AIS.
A track whose reports suddenly claim to be 20-120 s older (or newer) than they
arrive - with positions that are still self-consistent - has a bad clock or is
being re-broadcast with a delay.

* ``future_timestamp``: a report measured after it arrived (beyond ``future_tol_s``).
* ``timestamp_skew``: ``min_run`` consecutive reports of one track whose latency
  is off the source baseline (rolling median) by more than
  ``max(k * MAD, floor_s)``. One message delivered late by the network is a
  single outlier between normal ones, so it never builds a run. The run's
  latencies must also agree with each other within ``run_spread_s``: a skewed
  clock shifts every report by the same amount, while network delay is random
  (during a source outage only delayed messages get through, which otherwise
  looked like a run: 52 s, 80 s, 81 s).

Every report counts, in arrival order, including reports older than the newest
one seen (a negative skew makes exactly those), except exact duplicates.
"""

from __future__ import annotations

import statistics
from collections import OrderedDict, deque
from dataclasses import dataclass, field
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from tilab.detectors.base import IntegrityEvent, Severity
from tilab.model import Observation


class TimingConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    baseline_size: int = Field(default=500, ge=5)
    refresh_every: int = Field(default=50, ge=1)
    k_mad: float = Field(default=8.0, gt=0)
    floor_s: float = Field(default=10.0, ge=0)
    min_run: int = Field(default=3, ge=1)
    run_spread_s: float = Field(default=5.0, ge=0)
    future_tol_s: float = Field(default=2.0, ge=0)
    cooldown_s: float = Field(default=300.0, ge=0)
    max_tracks: int = Field(default=100_000, ge=1)
    severity: Severity = "warning"


@dataclass(slots=True)
class _Source:
    samples: deque[float]
    median: float | None = None
    mad: float = 0.0
    since_refresh: int = 0


@dataclass(slots=True)
class _Track:
    run: int = 0
    run_latency: float = 0.0
    seen: deque[datetime] = field(default_factory=lambda: deque(maxlen=16))
    fired: dict[str, datetime] = field(default_factory=dict)


class TimingDetector:
    """Per-source latency baseline + per-track run test (a :class:`Detector`)."""

    name = "timing"

    def __init__(self, config: TimingConfig | None = None) -> None:
        self.config = config or TimingConfig()
        self._sources: dict[str, _Source] = {}
        self._tracks: OrderedDict[str, _Track] = OrderedDict()

    def tick(self, now: datetime) -> list[IntegrityEvent]:
        return []

    def baseline(self, source: str) -> tuple[float, float] | None:
        s = self._sources.get(source)
        return None if s is None or s.median is None else (s.median, s.mad)

    def _source(self, obs: Observation) -> _Source:
        s = self._sources.get(obs.source)
        if s is None:
            s = self._sources[obs.source] = _Source(deque(maxlen=self.config.baseline_size))
        return s

    def _cooled(self, st: _Track, rule: str, at: datetime) -> bool:
        last = st.fired.get(rule)
        if last is not None and abs((at - last).total_seconds()) < self.config.cooldown_s:
            return False
        st.fired[rule] = at
        return True

    def process(self, obs: Observation) -> list[IntegrityEvent]:
        cfg = self.config
        st = self._tracks.get(obs.track_key)
        if st is None:
            st = self._tracks[obs.track_key] = _Track()
            while len(self._tracks) > cfg.max_tracks:
                self._tracks.popitem(last=False)
        else:
            self._tracks.move_to_end(obs.track_key)
        if obs.observed_at in st.seen:
            return []  # duplicate delivery
        st.seen.append(obs.observed_at)
        latency = obs.latency_s
        events: list[IntegrityEvent] = []
        if -latency > cfg.future_tol_s and self._cooled(st, "future_timestamp", obs.observed_at):
            events.append(
                IntegrityEvent(
                    "future_timestamp",
                    "warning",
                    obs.track_key,
                    obs.observed_at,
                    f"Report timestamped {-latency:.0f}s after it arrived",
                    {"latency_s": round(latency, 2)},
                    score=-latency,
                )
            )

        src = self._source(obs)
        anomalous = False
        if src.median is not None:
            dev = abs(latency - src.median)
            limit = max(cfg.k_mad * src.mad, cfg.floor_s)
            anomalous = dev > limit
        if anomalous:
            if st.run and abs(latency - st.run_latency) <= cfg.run_spread_s:
                st.run += 1
            else:
                st.run, st.run_latency = 1, latency
            if st.run >= cfg.min_run and self._cooled(st, "timestamp_skew", obs.observed_at):
                assert src.median is not None
                events.append(
                    IntegrityEvent(
                        "timestamp_skew",
                        cfg.severity,
                        obs.track_key,
                        obs.observed_at,
                        f"Latency {latency:.0f}s vs {obs.source} baseline {src.median:.1f}s "
                        f"for {st.run} reports in a row",
                        {"latency_s": round(latency, 2), "baseline_s": round(src.median, 2)},
                        score=abs(latency - src.median),
                    )
                )
        else:
            st.run = 0
            src.samples.append(latency)  # keep outliers out of the baseline
        src.since_refresh += 1
        if src.median is None and len(src.samples) >= 20 or src.since_refresh >= cfg.refresh_every:
            if src.samples:
                src.median = statistics.median(src.samples)
                src.mad = statistics.median(abs(x - src.median) for x in src.samples)
            src.since_refresh = 0
        return events
