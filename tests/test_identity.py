import pytest

from tests.det_helpers import sim_truth
from tests.traffic_helpers import make_obs
from tilab.detectors.base import run_detectors
from tilab.detectors.identity import IdentityConfig, IdentityDetector, valid_id
from tilab.model import EntityKind


@pytest.mark.parametrize(
    ("kind", "eid", "ok"),
    [
        (EntityKind.AIRCRAFT, "a1b2c3", True),
        (EntityKind.AIRCRAFT, "000000", False),
        (EntityKind.AIRCRAFT, "ffffff", False),
        (EntityKind.AIRCRAFT, "a1b2c", False),
        (EntityKind.AIRCRAFT, "g1b2c3", False),
        (EntityKind.VESSEL, "366123456", True),
        (EntityKind.VESSEL, "999000001", False),
        (EntityKind.VESSEL, "36612345", False),
        (EntityKind.VESSEL, "123456789", False),
    ],
)
def test_id_format(kind: EntityKind, eid: str, ok: bool) -> None:
    assert valid_id(kind, eid) is ok


def test_quiet_on_clean_traffic() -> None:
    assert run_detectors(sim_truth(1), [IdentityDetector()]) == []


def test_name_change_fires_once_and_unknown_is_not_a_change() -> None:
    det = IdentityDetector()
    assert det.process(make_obs(t=0, callsign="SWA123")) == []
    assert det.process(make_obs(t=5, callsign=None)) == []
    ev = det.process(make_obs(t=10, callsign="AAL9"))
    assert [e.rule for e in ev] == ["identity_swap"]
    assert ev[0].details == {"previous": "SWA123", "current": "AAL9"}
    assert det.process(make_obs(t=15, callsign="AAL9")) == []
    assert det.tick(make_obs().observed_at) == []


def test_invalid_id_once_per_track_and_can_be_disabled() -> None:
    det = IdentityDetector(IdentityConfig(max_tracks=1))
    assert [e.rule for e in det.process(make_obs(entity_id="000000"))] == ["invalid_id"]
    assert det.process(make_obs(t=5, entity_id="000000")) == []
    off = IdentityDetector(IdentityConfig(check_id_format=False))
    assert off.process(make_obs(entity_id="000000")) == []
