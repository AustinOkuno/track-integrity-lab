"""Reproducible multi-seed benchmark (a pure function of :class:`BenchmarkConfig`).

Experiments
-----------
1. **Injected faults.** For every test seed: simulate a fault-free day, inject
   every fault type (:func:`tilab.faults.inject_faults`), run each detector
   *separately* on the same stream (so every event is attributed to the
   detector that raised it), and score the union and each detector alone.
2. **Messy delivery, no faults.** Drops, duplicates, late delivery and source
   outages but no injected faults: every alarm except a ``source_dropout``
   (the outages) is a false alarm caused by transport, not by the data.
3. **Throughput.** Wall-clock time per ``process`` call per detector.

Seeds are scored one at a time and counts are summed (micro-average), which
keeps entity IDs untouched (suffixing IDs per seed would break the ID-format
check) and gives the bootstrap its resampling unit (:mod:`tilab.eval.stats`).

Event vs alarm level (SkyWatch lesson): detectors emit *events*; an operator
sees *alarms*. Same rule + same track within ``alarm_window_s`` = one alarm.
"""

from __future__ import annotations

import statistics
import time
from collections import defaultdict
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from tilab.detectors import default_detectors
from tilab.detectors.base import Detector, IntegrityEvent
from tilab.eval.metrics import _track_hours
from tilab.eval.stats import Interval, bootstrap, ratio
from tilab.faults import FAULT_TYPES, FaultConfig, FaultedData, FaultLabel, inject_faults
from tilab.model import Observation
from tilab.sim import DEFAULT_START, Messiness, SimConfig, simulate

DetectorSet = Callable[[], list[Detector]]


@dataclass(frozen=True)
class BenchmarkConfig:
    seeds: tuple[int, ...] = tuple(range(1, 11))
    duration_s: float = 1800.0
    faults: FaultConfig = field(default_factory=FaultConfig)
    tolerance_s: float = 30.0
    alarm_window_s: float = 60.0
    include_ml: bool = True
    ml_train_seeds: tuple[int, ...] = (1001, 1002, 1003)
    ml_val_seeds: tuple[int, ...] = (2001, 2002)
    bootstrap_resamples: int = 2000

    def sim(self, seed: int, messiness: Messiness | None = None) -> SimConfig:
        # Each seed is its own simulated day so runs never overlap in time.
        return SimConfig(
            seed=seed,
            start=DEFAULT_START + timedelta(days=seed),
            duration_s=self.duration_s,
            messiness=messiness or Messiness(),
        )


# --------------------------------------------------------------------------- matching
def label_hits(
    events: Sequence[IntegrityEvent], labels: Sequence[FaultLabel], tolerance_s: float
) -> tuple[list[float | None], list[bool]]:
    """Per label: detection latency (first matching event - label start, >= 0) or
    None if missed. Per event: whether it matches any label. Matching is
    rule-agnostic: same track key, time within the label +/- tolerance."""
    tol = timedelta(seconds=tolerance_s)
    by_key: dict[str, list[int]] = defaultdict(list)
    for i, lb in enumerate(labels):
        by_key[lb.track_key].append(i)
    first: list[datetime | None] = [None] * len(labels)
    matched: list[bool] = []
    for ev in events:
        hit = False
        for i in by_key.get(ev.track_key, ()):
            lb = labels[i]
            if lb.start - tol <= ev.observed_at <= lb.end + tol:
                hit = True
                f = first[i]
                if f is None or ev.observed_at < f:
                    first[i] = ev.observed_at
        matched.append(hit)
    lat = [
        None if f is None else max(0.0, (f - lb.start).total_seconds())
        for f, lb in zip(first, labels, strict=True)
    ]
    return lat, matched


def group_alarms(events: Iterable[IntegrityEvent], window_s: float) -> list[list[IntegrityEvent]]:
    """Chain events with the same (rule, track) whose gap is <= ``window_s``."""
    window = timedelta(seconds=window_s)
    chains: dict[tuple[str, str], list[list[IntegrityEvent]]] = {}
    for ev in sorted(events, key=lambda e: (e.rule, e.track_key, e.observed_at)):
        cs = chains.setdefault((ev.rule, ev.track_key), [])
        if cs and ev.observed_at - cs[-1][-1].observed_at <= window:
            cs[-1].append(ev)
        else:
            cs.append([ev])
    return [c for cs in chains.values() for c in cs]


# --------------------------------------------------------------------------- per seed
@dataclass
class SeedResult:
    seed: int
    n_obs: int
    n_clean_obs: int
    track_hours: float
    labels: list[FaultLabel]
    events: dict[str, list[IntegrityEvent]]
    """Detector name -> its events on this seed."""
    timings: dict[str, list[float]]
    """Detector name -> seconds per process() call (sampled)."""


class BatchDetector:
    """A detector that scores a whole recording at once (the ML baseline: one
    sklearn call per observation made SkyWatch's benchmark take 6 minutes)."""

    def __init__(self, name: str, fn: Callable[[list[Observation]], list[IntegrityEvent]]) -> None:
        self.name = name
        self.fn = fn

    def process(self, obs: Observation) -> list[IntegrityEvent]:  # pragma: no cover
        raise NotImplementedError("batch only")

    def tick(self, now: datetime) -> list[IntegrityEvent]:
        return []


def _run_timed(
    obs: Sequence[Observation], det: Detector, sample_every: int = 10
) -> tuple[list[IntegrityEvent], list[float]]:
    if isinstance(det, BatchDetector):
        t0 = time.perf_counter()
        batch = det.fn(list(obs))
        per_obs = (time.perf_counter() - t0) / max(1, len(obs))
        return sorted(batch, key=lambda e: e.observed_at), [per_obs]
    events: list[IntegrityEvent] = []
    timings: list[float] = []
    last_tick: datetime | None = None
    for i, o in enumerate(sorted(obs, key=lambda o: o.received_at)):
        if last_tick is None or (o.received_at - last_tick).total_seconds() >= 1.0:
            events.extend(det.tick(o.received_at))
            last_tick = o.received_at
        if i % sample_every == 0:
            t0 = time.perf_counter()
            events.extend(det.process(o))
            timings.append(time.perf_counter() - t0)
        else:
            events.extend(det.process(o))
    events.sort(key=lambda e: e.observed_at)
    return events, timings


def _ml_detector_factory(cfg: BenchmarkConfig) -> Callable[[], Detector] | None:
    if not cfg.include_ml:
        return None
    try:
        from tilab.detectors.ml import detect_batch, train_detector
    except ImportError:  # pragma: no cover - ml extra not installed
        return None

    def messy_clean(seeds: Sequence[int]) -> list[list[Observation]]:
        return [simulate(cfg.sim(s, Messiness.messy())).observations for s in seeds]

    # Train and calibrate on what production feeds it: messy, fault-free days
    # (SkyWatch lesson). Each seed is scored as its own recording.
    train = [o for run in messy_clean(cfg.ml_train_seeds) for o in run]
    val = [o for run in messy_clean(cfg.ml_val_seeds) for o in run]
    model = train_detector(train, val, target_false_alarm_rate=0.001)
    return lambda: BatchDetector("ml", lambda obs: detect_batch(model, obs))


def run_seed(
    seed: int,
    observations: list[Observation],
    labels: list[FaultLabel],
    n_clean: int,
    detectors: list[Detector],
) -> SeedResult:
    events: dict[str, list[IntegrityEvent]] = {}
    timings: dict[str, list[float]] = {}
    for d in detectors:
        events[d.name], timings[d.name] = _run_timed(observations, d)
    return SeedResult(
        seed, len(observations), n_clean, _track_hours(observations), labels, events, timings
    )


# --------------------------------------------------------------------------- results
@dataclass(frozen=True)
class FaultRow:
    fault_type: str
    n_faults: int
    detected: int
    latency_p50_s: float | None
    latency_p90_s: float | None
    latency_max_s: float | None

    @property
    def recall(self) -> float:
        return self.detected / self.n_faults if self.n_faults else 1.0


@dataclass
class BenchmarkResult:
    config: BenchmarkConfig
    detectors: list[str]
    seeds: list[SeedResult]
    messy: list[SeedResult]
    runtime_s: float
    summary: dict[str, Interval] = field(default_factory=dict)
    """Deployed detectors (everything but the ML baseline)."""
    summary_with_ml: dict[str, Interval] = field(default_factory=dict)
    per_fault: list[FaultRow] = field(default_factory=list)
    matrix: dict[str, dict[str, float]] = field(default_factory=dict)
    """Detector -> fault type -> recall when it runs alone."""
    ablation: dict[str, dict[str, float]] = field(default_factory=dict)
    """Detector removed -> fault type -> recall of the remaining set."""
    per_detector: dict[str, dict[str, float]] = field(default_factory=dict)
    messy_false_alarms: dict[str, dict[str, float]] = field(default_factory=dict)
    throughput: dict[str, dict[str, float]] = field(default_factory=dict)
    sweeps: dict[str, list[dict[str, float]]] = field(default_factory=dict)


def _pct(xs: Sequence[float], q: float) -> float | None:
    if not xs:
        return None
    s = sorted(xs)
    return s[min(len(s) - 1, int(q * len(s)))]


def _counts(
    r: SeedResult, names: Sequence[str], tol: float, alarm_window_s: float
) -> dict[str, float]:
    events = sorted((e for n in names for e in r.events.get(n, ())), key=lambda e: e.observed_at)
    lat, matched = label_hits(events, r.labels, tol)
    alarms = group_alarms(events, alarm_window_s)
    # An alarm is true if *any* of its events matches (judge each event).
    hit_ids = {id(e) for e, m in zip(events, matched, strict=True) if m}
    true_alarms = sum(1 for a in alarms if any(id(e) in hit_ids for e in a))
    return {
        "events": len(events),
        "true_events": sum(matched),
        "false_events": len(events) - sum(matched),
        "alarms": len(alarms),
        "true_alarms": true_alarms,
        "false_alarms": len(alarms) - true_alarms,
        "labels": len(r.labels),
        "detected": sum(1 for x in lat if x is not None),
        "track_hours": r.track_hours,
    }


def _recall_by_fault(
    rows: Sequence[SeedResult], names: Sequence[str], tol: float
) -> dict[str, float]:
    n: dict[str, int] = defaultdict(int)
    hit: dict[str, int] = defaultdict(int)
    for r in rows:
        events = sorted(
            (e for nm in names for e in r.events.get(nm, ())), key=lambda e: e.observed_at
        )
        lat, _ = label_hits(events, r.labels, tol)
        for lb, x in zip(r.labels, lat, strict=True):
            n[lb.fault_type] += 1
            hit[lb.fault_type] += x is not None
    return {ft: hit[ft] / n[ft] for ft in FAULT_TYPES if n[ft]}


def _sweep(rows: Sequence[SeedResult], name: str, tol: float) -> list[dict[str, float]]:
    """Precision / recall of one scored detector as its threshold rises."""
    scored: list[tuple[float, bool]] = []
    for r in rows:
        evs = [e for e in r.events.get(name, ()) if e.score is not None]
        _, matched = label_hits(evs, r.labels, tol)
        scored.extend((float(e.score or 0.0), m) for e, m in zip(evs, matched, strict=True))
    if not scored:
        return []
    scores = sorted({s for s, _ in scored})
    picks = sorted({scores[int(q * (len(scores) - 1))] for q in (0, 0.1, 0.25, 0.5, 0.75, 0.9)})
    out = []
    for thr in picks:
        kept = [m for s, m in scored if s >= thr]
        out.append(
            {
                "threshold": round(thr, 3),
                "events": len(kept),
                "precision": round(sum(kept) / len(kept), 4) if kept else 1.0,
                "true_events": sum(kept),
            }
        )
    return out


def _summary(
    seeds: Sequence[SeedResult], names: Sequence[str], cfg: BenchmarkConfig
) -> dict[str, Interval]:
    rows = [_counts(r, names, cfg.tolerance_s, cfg.alarm_window_s) for r in seeds]
    b = cfg.bootstrap_resamples
    return {
        "precision_events": bootstrap(rows, ratio("true_events", "events"), b),
        "precision_alarms": bootstrap(rows, ratio("true_alarms", "alarms"), b),
        "recall": bootstrap(rows, ratio("detected", "labels"), b),
        "false_alarms_per_track_hour": bootstrap(
            rows, ratio("false_alarms", "track_hours", empty=0.0), b
        ),
    }


def run_benchmark(
    cfg: BenchmarkConfig | None = None, detector_set: DetectorSet = default_detectors
) -> BenchmarkResult:
    cfg = cfg or BenchmarkConfig()
    t_start = time.perf_counter()
    ml = _ml_detector_factory(cfg)

    def make() -> list[Detector]:
        dets = detector_set()
        return [*dets, ml()] if ml is not None else dets

    names = [d.name for d in make()]
    seeds: list[SeedResult] = []
    messy: list[SeedResult] = []
    for seed in cfg.seeds:
        clean = simulate(cfg.sim(seed)).observations
        data: FaultedData = inject_faults(clean, cfg.faults, seed=seed)
        n_clean = sum(1 for o in data.observations if data.is_clean(o))
        seeds.append(run_seed(seed, data.observations, data.labels, n_clean, make()))

        m = simulate(cfg.sim(seed, Messiness.messy()))
        outage_labels = [
            FaultLabel("source_dropout", f"source:{w.source}", w.start, w.end) for w in m.outages
        ]
        messy.append(run_seed(seed, m.observations, outage_labels, len(m.observations), make()))

    res = BenchmarkResult(cfg, names, seeds, messy, 0.0)
    tol, aw = cfg.tolerance_s, cfg.alarm_window_s
    # Headline = the deployed set (every detector except the ML baseline, which
    # is reported separately: it is the comparison, not the product).
    deployed = [n for n in names if n != "ml"]
    res.summary = _summary(seeds, deployed, cfg)
    if "ml" in names:
        res.summary_with_ml = _summary(seeds, names, cfg)

    lat_by_ft: dict[str, list[float | None]] = defaultdict(list)
    for r in seeds:
        events = sorted((e for n in deployed for e in r.events[n]), key=lambda e: e.observed_at)
        lat, _ = label_hits(events, r.labels, tol)
        for lb, x in zip(r.labels, lat, strict=True):
            lat_by_ft[lb.fault_type].append(x)
    for ft in FAULT_TYPES:
        xs = lat_by_ft.get(ft)
        if not xs:
            continue
        got = [x for x in xs if x is not None]
        res.per_fault.append(
            FaultRow(ft, len(xs), len(got), _pct(got, 0.5), _pct(got, 0.9), max(got, default=None))
        )

    for n in names:
        res.matrix[n] = _recall_by_fault(seeds, [n], tol)
        res.ablation[n] = _recall_by_fault(seeds, [m for m in names if m != n], tol)
        c = [_counts(r, [n], tol, aw) for r in seeds]
        ev = sum(x["events"] for x in c)
        al = sum(x["alarms"] for x in c)
        hours = sum(x["track_hours"] for x in c)
        res.per_detector[n] = {
            "events": ev,
            "alarms": al,
            "precision_events": sum(x["true_events"] for x in c) / ev if ev else 1.0,
            "precision_alarms": sum(x["true_alarms"] for x in c) / al if al else 1.0,
            "false_alarms_per_track_hour": sum(x["false_alarms"] for x in c) / hours,
        }
        mc = [_counts(r, [n], tol, aw) for r in messy]
        mh = sum(x["track_hours"] for x in mc)
        res.messy_false_alarms[n] = {
            "false_alarms": sum(x["false_alarms"] for x in mc),
            "per_track_hour": sum(x["false_alarms"] for x in mc) / mh,
            "outages_detected": sum(x["detected"] for x in mc),
            "outages": sum(x["labels"] for x in mc),
        }
        t = [x for r in seeds for x in r.timings[n]]
        n_obs = sum(r.n_obs for r in seeds)
        mean = statistics.fmean(t)
        res.throughput[n] = {
            "obs_per_s": 1.0 / mean if mean else 0.0,
            "p50_us": (_pct(t, 0.5) or 0.0) * 1e6,
            "p99_us": (_pct(t, 0.99) or 0.0) * 1e6,
            "observations": n_obs,
        }
        sw = _sweep(seeds, n, tol)
        if sw:
            res.sweeps[n] = sw
    mean_all = sum(1.0 / v["obs_per_s"] for v in res.throughput.values() if v["obs_per_s"])
    res.throughput["all"] = {"obs_per_s": 1.0 / mean_all if mean_all else 0.0}
    res.runtime_s = time.perf_counter() - t_start
    return res


def to_jsonable(res: BenchmarkResult) -> dict[str, Any]:
    """Compact, deterministic-structure dict (no raw events) for results.json."""
    return {
        "seeds": list(res.config.seeds),
        "duration_s": res.config.duration_s,
        "detectors": res.detectors,
        "summary_with_ml": {
            k: [round(v.value, 4), round(v.low, 4), round(v.high, 4)]
            for k, v in res.summary_with_ml.items()
        },
        "summary": {
            k: [round(v.value, 4), round(v.low, 4), round(v.high, 4)]
            for k, v in res.summary.items()
        },
        "per_fault": [
            {
                "fault_type": f.fault_type,
                "faults": f.n_faults,
                "detected": f.detected,
                "recall": round(f.recall, 4),
                "latency_p50_s": f.latency_p50_s,
                "latency_p90_s": f.latency_p90_s,
            }
            for f in res.per_fault
        ],
        "matrix": {d: {k: round(v, 4) for k, v in m.items()} for d, m in res.matrix.items()},
        "per_detector": {
            d: {k: round(v, 4) for k, v in m.items()} for d, m in res.per_detector.items()
        },
        "messy_false_alarms": {
            d: {k: round(v, 4) for k, v in m.items()} for d, m in res.messy_false_alarms.items()
        },
        "throughput": {
            d: {k: round(v, 1) for k, v in m.items()} for d, m in res.throughput.items()
        },
    }
