"""Export one simulated, fault-injected, scored run as compact JSON for the static
demo page in ``site/`` (``tilab export-demo``).

The run uses **messy** delivery (drops, duplicates, late messages, a receiver
outage): that is what a real receiver sees, and it is what produces the false
positives and misses a reviewer should be able to inspect. A clean-delivery run
would show a flattering 100 % / 100 % and teach nothing.

The output is a pure function of ``(seed, duration_s, max_points)`` and of the
detector / fault code: same arguments -> byte-identical JSON (sorted keys,
stable ordering, rounded floats). Everything is generic over rule names and
fault types so new detectors and faults appear without changing this module.

Schema (all times are seconds from ``meta.start``):

* ``meta``: seed, duration_s, start (ISO UTC), messy, bounds, fault_config
* ``tracks``: ``[{key, kind, callsign, callsigns, points: [[t, lat, lon, fault|null]]}]``
* ``labels``: ``[{id, fault_type, track_key, start, end, detected, first_detection}]``
* ``events``: ``[{id, rule, severity, track_key, t, message, score, matched, label_ids}]``
* ``metrics``: headline numbers plus ``per_fault`` and ``per_rule``
* ``fault_types`` / ``rules``: the names that occur, for the legend

``source:<name>`` keys (source dropout, silent receiver) have no track.
"""

from __future__ import annotations

import json
from collections import defaultdict
from datetime import datetime, timedelta
from typing import Any

from tilab.detectors import default_detectors, run_detectors
from tilab.detectors.base import IntegrityEvent
from tilab.eval.metrics import EvaluationResult, evaluate
from tilab.faults import FAULT_TYPES, FaultConfig, FaultedData, FaultLabel, inject_faults
from tilab.model import Observation
from tilab.sim import Messiness, SimConfig, simulate

TOLERANCE_S = 30.0
"""Same matching tolerance as :func:`tilab.eval.metrics.evaluate`'s default."""

MAX_POINTS = 60_000
"""Point budget: above it, clean points are thinned (faulted points never are)."""

DEMO_FAULTS = FaultConfig(
    position_jump_rate=0.3,
    altitude_spike_rate=0.3,
    kinematic_rate=0.3,
    duplicate_id_rate=0.15,
    spoof_clusters=1,
    source_dropouts=1,
    gradual_drift_rate=0.3,
    timestamp_skew_rate=0.15,
    identity_swap_rate=0.1,
)
"""Higher round-1 rates than the benchmark default so every fault type shows up
several times on one 20-minute map."""


def _off(t: datetime, t0: datetime) -> float:
    return round((t - t0).total_seconds(), 1)


def _r(x: float | None, nd: int) -> float | None:
    return None if x is None else round(x, nd)


def _tracks(
    data: FaultedData, t0: datetime, max_points: int
) -> tuple[list[dict[str, Any]], list[float]]:
    by_key: dict[str, list[Observation]] = defaultdict(list)
    for o in data.observations:
        by_key[o.track_key].append(o)

    rows: dict[str, list[tuple[float, float, float, str | None]]] = {}
    meta: dict[str, tuple[str, list[str]]] = {}
    for key in sorted(by_key):
        obs = by_key[key]
        seen: set[tuple[float, float, float]] = set()
        pts: list[tuple[float, float, float, str | None]] = []
        for o in obs:
            p = (_off(o.observed_at, t0), round(o.lat, 5), round(o.lon, 5))
            if p in seen:  # messy-delivery duplicate of the same report
                continue
            seen.add(p)
            pts.append((*p, data.faulted_points.get((key, o.observed_at))))
        pts.sort(key=lambda p: (p[0], p[1], p[2], p[3] or ""))
        rows[key] = pts
        callsigns: list[str] = []
        for o in sorted(obs, key=lambda o: o.observed_at):
            if o.callsign and o.callsign not in callsigns:
                callsigns.append(o.callsign)
        meta[key] = (obs[0].kind.value, callsigns)

    total = sum(len(p) for p in rows.values())
    stride = max(1, -(-total // max_points))  # ceil division
    tracks: list[dict[str, Any]] = []
    lats: list[float] = []
    lons: list[float] = []
    for key, pts in rows.items():
        if stride > 1:
            pts = [
                p
                for i, p in enumerate(pts)
                if p[3] is not None or i % stride == 0 or i == len(pts) - 1
            ]
        lats.extend(p[1] for p in pts)
        lons.extend(p[2] for p in pts)
        kind, callsigns = meta[key]
        tracks.append(
            {
                "key": key,
                "kind": kind,
                "callsign": callsigns[0] if callsigns else None,
                "callsigns": callsigns,
                "points": [list(p) for p in pts],
            }
        )
    bounds = [min(lats), min(lons), max(lats), max(lons)] if lats else [0.0, 0.0, 0.0, 0.0]
    return tracks, bounds


def _match(
    events: list[IntegrityEvent], labels: list[FaultLabel], tol_s: float
) -> tuple[list[list[int]], dict[int, datetime]]:
    """Per event, the indices of the labels it matches (same rule as ``evaluate``),
    and per label the time of its first matching event."""
    tol = timedelta(seconds=tol_s)
    by_key: dict[str, list[int]] = defaultdict(list)
    for i, lb in enumerate(labels):
        by_key[lb.track_key].append(i)
    hits: list[list[int]] = []
    first: dict[int, datetime] = {}
    for ev in events:
        mine = [
            i
            for i in by_key.get(ev.track_key, ())
            if labels[i].start - tol <= ev.observed_at <= labels[i].end + tol
        ]
        for i in mine:
            if i not in first or ev.observed_at < first[i]:
                first[i] = ev.observed_at
        hits.append(mine)
    return hits, first


def _metrics(r: EvaluationResult) -> dict[str, Any]:
    return {
        "n_observations": r.n_observations,
        "n_clean_observations": r.n_clean_observations,
        "track_hours": round(r.track_hours, 3),
        "n_events": r.n_events,
        "true_events": r.true_events,
        "false_events": r.false_events,
        "n_faults": sum(m.n_faults for m in r.per_fault.values()),
        "detected_faults": sum(m.detected for m in r.per_fault.values()),
        "precision": round(r.precision, 4),
        "recall": round(r.recall, 4),
        "f1": round(r.f1, 4),
        "false_alarms_per_track_hour": round(r.false_alarms_per_track_hour, 3),
        "false_alarms_per_1k_clean_obs": round(r.false_alarms_per_1k_clean_obs, 3),
        "latency_mean_s": _r(r.latency_mean_s, 1),
        "per_fault": {
            ft: {
                "n_faults": m.n_faults,
                "detected": m.detected,
                "recall": round(m.recall, 4),
                "latency_mean_s": _r(m.latency_mean_s, 1),
            }
            for ft, m in sorted(r.per_fault.items())
        },
        "per_rule": {
            rule: {"events": m.events, "true_events": m.true_events}
            for rule, m in sorted(r.per_rule.items())
        },
    }


def export_demo(
    seed: int = 7, duration_s: float = 1200.0, max_points: int = MAX_POINTS
) -> dict[str, Any]:
    """Simulate, inject faults, run every default detector, score, and return the
    JSON-serialisable demo payload (see the module docstring for the schema)."""
    cfg = SimConfig(seed=seed, duration_s=duration_s, messiness=Messiness.messy())
    sim = simulate(cfg)
    data = inject_faults(sim.observations, DEMO_FAULTS, seed=seed)
    events = run_detectors(data.observations, default_detectors())
    # Stable order independent of detector registration order.
    events = sorted(
        events, key=lambda e: (e.observed_at, e.track_key, e.rule, e.message, e.score or 0.0)
    )
    result = evaluate(events, data, detector="default", tolerance_s=TOLERANCE_S)
    t0 = cfg.start

    tracks, bounds = _tracks(data, t0, max_points)
    hits, first = _match(events, data.labels, TOLERANCE_S)

    labels = [
        {
            "id": i,
            "fault_type": lb.fault_type,
            "track_key": lb.track_key,
            "start": _off(lb.start, t0),
            "end": _off(lb.end, t0),
            "detected": i in first,
            "first_detection": _off(first[i], t0) if i in first else None,
        }
        for i, lb in enumerate(data.labels)
    ]
    out_events = [
        {
            "id": i,
            "rule": ev.rule,
            "severity": ev.severity,
            "track_key": ev.track_key,
            "t": _off(ev.observed_at, t0),
            "message": ev.message,
            "score": _r(ev.score, 4),
            "matched": bool(hits[i]),
            "label_ids": hits[i],
        }
        for i, ev in enumerate(events)
    ]
    present = {lb.fault_type for lb in data.labels}
    return {
        "meta": {
            "generator": "tilab export-demo",
            "seed": seed,
            "duration_s": duration_s,
            "start": t0.isoformat(),
            "messy": True,
            "tolerance_s": TOLERANCE_S,
            "bounds": [round(b, 5) for b in bounds],
            "fault_config": json.loads(DEMO_FAULTS.model_dump_json()),
        },
        "tracks": tracks,
        "labels": labels,
        "events": out_events,
        "metrics": _metrics(result),
        "fault_types": [ft for ft in FAULT_TYPES if ft in present]
        + sorted(present - set(FAULT_TYPES)),
        "rules": sorted({ev.rule for ev in events}),
    }


def to_json(payload: dict[str, Any]) -> str:
    """Canonical serialisation: sorted keys, compact, trailing newline."""
    return json.dumps(payload, sort_keys=True, separators=(",", ":"), allow_nan=False) + "\n"
