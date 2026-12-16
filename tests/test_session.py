import json

import pytest

from audio_bridge.audio import PACKET_BYTES, AudioStream
from audio_bridge.backend import SimulatedMixer
from audio_bridge.config import authorized, new_config
from audio_bridge.session import Session


@pytest.fixture
def mixer():
    return SimulatedMixer()


@pytest.fixture
async def session(tmp_path, mixer):
    result = Session(mixer, tmp_path, simulated=True)
    yield result
    result.end()


async def test_disconnect_restores_every_control(session, mixer):
    before = mixer.controls()
    session.start(object())
    session.control({"type": "mute_all"})
    session.control({"type": "set", "id": "output:demo", "volume": 0.1})
    assert all(item["muted"] for item in mixer.controls())
    assert session.end() == []
    assert mixer.controls() == before
    assert not session.journal.exists()


async def test_indicator_is_required_before_audio_capture(session, monkeypatch):
    states = []

    def indicate(live):
        states.append(live)
        if live:
            raise RuntimeError("Desktop is unavailable")

    def unexpected_capture(*args, **kwargs):
        pytest.fail("Capture started without a visible indicator")

    monkeypatch.setattr(AudioStream, "start", unexpected_capture)
    session.indicator = indicate
    with pytest.raises(RuntimeError, match="Desktop is unavailable"):
        session.start(object())
    assert states == [True, False]
    assert not session.active
    assert not session.journal.exists()


async def test_keep_mutes_restores_volumes_and_preserves_mute_states(session, mixer):
    session.start(object())
    session.control({"type": "mute_all"})
    session.control({"type": "set", "id": "output:demo", "volume": 0.1, "muted": False})
    assert session.end(keep_mutes=True) == []
    assert mixer.values["output:demo"]["volume"] == 0.65
    assert mixer.values["output:demo"]["muted"] is False
    assert mixer.values["input:demo"]["muted"] is True


async def test_new_application_is_journaled_before_changes(session, mixer):
    session.start(object())
    mixer.values["app:new"] = dict(
        id="app:new", kind="app", name="New app", volume=0.23, muted=False
    )
    session.control({"type": "mute_apps"})
    saved = json.loads(session.journal.read_text())["controls"]
    assert next(item for item in saved if item["id"] == "app:new")["muted"] is False
    assert not mixer.values["output:demo"]["muted"]
    assert mixer.values["app:new"]["muted"]
    session.end()
    assert mixer.values["app:new"]["muted"] is False


async def test_group_unmute_preserves_existing_mutes_and_current_volume(session, mixer):
    mixer.values["app:quiet"] = dict(
        id="app:quiet", kind="app", name="Already muted", volume=0.23, muted=True
    )
    session.start(object())
    session.control({"type": "mute_apps"})
    session.control({"type": "set", "id": "app:demo", "volume": 0.3})
    session.control({"type": "mute_apps", "muted": False})
    assert not mixer.values["app:demo"]["muted"]
    assert mixer.values["app:demo"]["volume"] == 0.3
    assert mixer.values["app:quiet"]["muted"]
    assert not session.muted_apps
    session.end()


async def test_crash_recovery_restores_durable_snapshot(session, mixer, tmp_path):
    before = mixer.controls()
    session.start(object())
    session.control({"type": "mute_all"})
    restarted = Session(mixer, tmp_path, simulated=True)
    assert restarted.recover() == []
    assert mixer.controls() == before
    assert not restarted.journal.exists()


async def test_failed_restoration_retains_journal_and_blocks_next_session(session, mixer):
    session.start(object())
    session.control({"type": "mute_all"})
    device = mixer.values.pop("input:demo")
    assert session.end()
    assert session.journal.exists()
    with pytest.raises(ValueError, match="recovery"):
        session.start(object())
    mixer.values[device["id"]] = device
    assert session.recover() == []
    assert mixer.values["input:demo"]["muted"] is False


async def test_exited_app_does_not_block_device_restoration(session, mixer):
    session.start(object())
    session.control({"type": "mute_all"})
    mixer.values.pop("app:demo")
    assert session.end() == []


async def test_exclusive_owner_and_invalid_devices(session):
    with pytest.raises(ValueError, match="Invalid input"):
        session.start(object(), input_device=True)
    assert not session.active
    session.start(object(), input_device=0, output_device=1)
    with pytest.raises(ValueError, match="Another controller"):
        session.start(object())


async def test_failed_device_open_rolls_back_without_ending_session(session, monkeypatch):
    start = AudioStream.start

    def open_device(stream, input_device=None, output_device=None, *, capture=True):
        if output_device == 2:
            raise RuntimeError("This device is busy")
        start(stream, input_device, output_device, capture=capture)

    monkeypatch.setattr(AudioStream, "start", open_device)
    owner = object()
    session.start(owner, input_device=0, output_device=1)
    capture = session.stream.capture
    with pytest.raises(ValueError, match="previous devices"):
        session.switch_devices(0, 2, host_mic_enabled=True)
    assert session.owner is owner and session.devices == (0, 1)
    assert session.stream.capture is capture and session.stream.running
    assert session.journal.exists()


@pytest.mark.parametrize("value", [-1, 2, float("nan"), float("inf"), True, "0.5"])
async def test_invalid_volume_rejected_without_mutating_audio(session, mixer, value):
    before = mixer.controls()
    session.start(object())
    with pytest.raises(ValueError, match="Volume"):
        session.control(dict(type="set", id="output:demo", volume=value))
    assert mixer.controls() == before


async def test_audio_queue_drops_old_frames_and_validates_size():
    stream = AudioStream(simulated=True)
    stream.start()
    with pytest.raises(ValueError, match="PCM"):
        stream.receive(b"invalid")
    for index in range(20):
        stream.receive(bytes([index]) * PACKET_BYTES)
    assert stream.capture.qsize() == 6
    assert await stream.capture.get() == bytes([14]) * PACKET_BYTES
    stream.stop()


def test_pairing_stores_hash_and_validates_token():
    config, token = new_config("Office", 8443, "192.168.1.4")
    assert token not in json.dumps(config)
    assert authorized(config, token)
    assert not authorized(config, token + "wrong")
    assert not authorized(config, None)
