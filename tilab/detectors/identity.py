"""Identity detector: who a track *says* it is.

* ``identity_swap``: a live track's callsign / ship name changes. Aircraft keep
  one flight callsign for a flight and ships rarely rename mid-voyage, so a
  switch to another entity's name is how AIS identity spoofing looks.
* ``invalid_id``: an ID no real transponder uses - aircraft ICAO24 must be 6 hex
  digits and not 000000/FFFFFF; a ship MMSI must be 9 digits starting 2-7
  (the Maritime Identification Digits of a ship station).

A missing callsign (``None``) is "unknown", never a change.
"""

from __future__ import annotations

import re
from collections import OrderedDict
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from tilab.detectors.base import IntegrityEvent, Severity
from tilab.model import EntityKind, Observation

_ICAO = re.compile(r"[0-9a-f]{6}")
_MMSI = re.compile(r"[2-7][0-9]{8}")


class IdentityConfig(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)
    check_id_format: bool = True
    max_tracks: int = Field(default=100_000, ge=1)
    severity: Severity = "warning"


def valid_id(kind: EntityKind, entity_id: str) -> bool:
    if kind is EntityKind.AIRCRAFT:
        return bool(_ICAO.fullmatch(entity_id)) and entity_id not in ("000000", "ffffff")
    return bool(_MMSI.fullmatch(entity_id))


class IdentityDetector:
    """Callsign continuity and ID format checks (a :class:`Detector`)."""

    name = "identity"

    def __init__(self, config: IdentityConfig | None = None) -> None:
        self.config = config or IdentityConfig()
        self._callsign: OrderedDict[str, str | None] = OrderedDict()

    def tick(self, now: datetime) -> list[IntegrityEvent]:
        return []

    def process(self, obs: Observation) -> list[IntegrityEvent]:
        cfg = self.config
        key = obs.track_key
        events: list[IntegrityEvent] = []
        if key not in self._callsign:
            self._callsign[key] = obs.callsign
            while len(self._callsign) > cfg.max_tracks:
                self._callsign.popitem(last=False)
            if cfg.check_id_format and not valid_id(obs.kind, obs.entity_id):
                events.append(
                    IntegrityEvent(
                        "invalid_id",
                        cfg.severity,
                        key,
                        obs.observed_at,
                        f"{obs.entity_id!r} is not a valid "
                        f"{'ICAO24 address' if obs.kind is EntityKind.AIRCRAFT else 'ship MMSI'}",
                        {"entity_id": obs.entity_id},
                    )
                )
            return events
        self._callsign.move_to_end(key)
        old = self._callsign[key]
        new = obs.callsign
        if new is None:
            return events
        if old is not None and new != old:
            events.append(
                IntegrityEvent(
                    "identity_swap",
                    cfg.severity,
                    key,
                    obs.observed_at,
                    f"Name changed from {old!r} to {new!r}",
                    {"previous": old, "current": new},
                )
            )
        self._callsign[key] = new
        return events
