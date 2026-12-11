"""Shared detector contract: the event type, the streaming protocol, and a runner.

Every detector in :mod:`tilab.detectors` is a *streaming* object with two entry
points, so any mix of them can run side by side on one replay or live feed:

* ``process(obs)`` - called once per observation, in arrival (``received_at``)
  order, returns the events that observation triggered;
* ``tick(now)`` - called periodically with the stream's own clock, for checks
  that fire on *absence* of data (silence, staleness). Most detectors return [].

Detectors are pure: no I/O, no wall clock (``now`` is always passed in), so a
recording replays to identical events. All thresholds live in a pydantic config
on the detector so a what-if run can swap them.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Literal, Protocol, runtime_checkable

from tilab.model import Observation

Severity = Literal["info", "warning", "critical"]
DetailValue = float | int | str | bool | None


@dataclass(frozen=True)
class IntegrityEvent:
    rule: str
    """Detector-specific rule name, e.g. ``position_jump`` or ``position_drift``."""
    severity: Severity
    track_key: str
    """Track key (``aircraft:abc123``), or ``source:<name>`` for source-level rules."""
    observed_at: datetime
    message: str
    details: dict[str, DetailValue] = field(default_factory=dict)
    score: float | None = None
    """Continuous anomaly score where the detector has one (higher = worse), so
    the evaluator can sweep thresholds and draw precision-recall curves."""


@runtime_checkable
class Detector(Protocol):
    name: str

    def process(self, obs: Observation) -> list[IntegrityEvent]: ...

    def tick(self, now: datetime) -> list[IntegrityEvent]: ...


DetectorFactory = Callable[[], Detector]


def run_detectors(
    observations: Iterable[Observation],
    detectors: Sequence[Detector],
    tick_interval_s: float = 1.0,
) -> list[IntegrityEvent]:
    """Replay a recording in ``received_at`` order through every detector,
    ticking them from the stream's own clock. Returns events in time order."""
    events: list[IntegrityEvent] = []
    last_tick: datetime | None = None
    step = timedelta(seconds=tick_interval_s)
    for o in sorted(observations, key=lambda o: o.received_at):
        if last_tick is None or o.received_at - last_tick >= step:
            for d in detectors:
                events.extend(d.tick(o.received_at))
            last_tick = o.received_at
        for d in detectors:
            events.extend(d.process(o))
    events.sort(key=lambda e: e.observed_at)
    return events
