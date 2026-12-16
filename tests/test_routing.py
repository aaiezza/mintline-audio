import json

import pytest

from audio_bridge.backend import SimulatedMixer
from audio_bridge.routing import SimulatedRouter
from audio_bridge.session import Session


@pytest.fixture
async def routed_session(tmp_path):
    router = SimulatedRouter()
    session = Session(SimulatedMixer(), tmp_path, simulated=True, router=router)
    session.start(object())
    yield session, router
    session.end()


async def test_all_original_roles_and_flows_are_restored(routed_session):
    session, router = routed_session
    # Simulate distinct policies for the three Windows audio roles.
    session.end()
    router.apps["demo-app"]["output"] = ["speakers", None, "headphones"]
    before = router.snapshot()
    session.start(object())
    session.control(dict(type="route", id="demo-app", flow="output", device="headphones"))
    session.control(dict(type="route", id="demo-app", flow="input", device="microphone"))
    assert router.apps["demo-app"]["output"] == ["headphones"] * 3
    assert json.loads(session.journal.read_text())["routes"] == before
    assert session.end(keep_mutes=True) == []
    assert router.snapshot() == before


async def test_route_is_journaled_before_first_mutation(routed_session):
    session, router = routed_session
    original = router.set_route

    def checked_set(app_id, flow, device_id):
        saved = json.loads(session.journal.read_text())["routes"][0]
        assert saved["output"] == [None] * 3
        original(app_id, flow, device_id)

    router.set_route = checked_set
    session.control(dict(type="route", id="demo-app", flow="output", device="headphones"))


@pytest.mark.parametrize(
    "flow,device", [("other", None), ("input", "headphones"), ("output", "missing")]
)
async def test_route_validation(routed_session, flow, device):
    session, router = routed_session
    before = router.snapshot()
    with pytest.raises(ValueError):
        session.control(dict(type="route", id="demo-app", flow=flow, device=device))
    assert router.snapshot() == before


async def test_crash_recovery_restores_routes_and_volume(routed_session, tmp_path):
    session, router = routed_session
    before = router.snapshot()
    session.control(dict(type="route", id="demo-app", flow="output", device="headphones"))
    restarted = Session(session.mixer, tmp_path, simulated=True, router=router)
    assert restarted.recover() == []
    assert router.snapshot() == before


async def test_route_restore_failure_is_recoverable(routed_session):
    session, router = routed_session
    session.control(dict(type="route", id="demo-app", flow="output", device="headphones"))
    restore = router.restore

    def failed_restore(saved):
        raise RuntimeError("Reopen application to restore its route")

    router.restore = failed_restore
    assert session.end() == ["Reopen application to restore its route"]
    assert session.journal.exists()
    router.restore = restore
    assert session.recover() == []
