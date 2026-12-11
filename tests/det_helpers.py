"""Shared fixtures for detector tests: one clean simulated run, split by track."""

from __future__ import annotations

from functools import cache

from tilab.model import Observation
from tilab.sim import SimConfig, simulate, truth_by_track


@cache
def sim_truth(seed: int = 1, duration_s: float = 1200.0) -> tuple[Observation, ...]:
    return tuple(simulate(SimConfig(seed=seed, duration_s=duration_s)).truth)


def moving_track(prefix: str, seed: int = 1, min_speed: float = 50.0) -> list[Observation]:
    """The longest track of a kind that moves at least ``min_speed`` throughout."""
    tracks = truth_by_track(list(sim_truth(seed)))
    best = max(
        (
            pts
            for k, pts in tracks.items()
            if k.startswith(prefix) and all((o.speed_mps or 0) >= min_speed for o in pts)
        ),
        key=len,
    )
    return best
