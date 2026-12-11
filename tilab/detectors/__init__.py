"""Streaming integrity detectors. ``tilab.detectors.ml`` needs the ``ml`` extra
and is therefore not imported here."""

from tilab.detectors.base import Detector, IntegrityEvent, run_detectors
from tilab.detectors.drift import DriftDetector
from tilab.detectors.identity import IdentityDetector
from tilab.detectors.replay import ReplayDetector
from tilab.detectors.rules import IntegrityEngine, RulesConfig
from tilab.detectors.timing import TimingDetector

__all__ = [
    "Detector",
    "DriftDetector",
    "IdentityDetector",
    "ReplayDetector",
    "TimingDetector",
    "IntegrityEngine",
    "IntegrityEvent",
    "RulesConfig",
    "default_detectors",
    "run_detectors",
]


def default_detectors() -> list[Detector]:
    """Fresh instances of every rule-based detector with default config, in the
    order they run. New detectors register here so the CLI, the benchmark and
    the demo export all pick them up. (The ML detector needs training data and
    is added by the benchmark when the ``ml`` extra is installed.)"""
    return [
        IntegrityEngine(),
        DriftDetector(),
        ReplayDetector(),
        TimingDetector(),
        IdentityDetector(),
    ]
