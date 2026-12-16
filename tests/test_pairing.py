import json
import sys
from types import SimpleNamespace

import pytest

from audio_bridge.config import atomic_json, authorized, new_config
from audio_bridge.pairing import protect_key, read_key, rotate_key


@pytest.fixture
def key_store(tmp_path, monkeypatch):
    sealed = {}

    def protect(data, *_):
        blob = str(len(sealed)).encode()
        sealed[blob] = data
        return blob

    monkeypatch.setitem(
        sys.modules,
        "win32crypt",
        SimpleNamespace(
            CryptProtectData=protect,
            CryptUnprotectData=lambda blob, *_: ("", sealed[blob]),
        ),
    )
    monkeypatch.setitem(sys.modules, "pywintypes", SimpleNamespace(error=OSError))
    config, key = new_config("Test host", 8443, "192.168.50.20")
    atomic_json(tmp_path / "config.json", config)
    return tmp_path, config, key


def test_upgrade_preserves_hash_until_explicit_rotation(key_store):
    directory, original, old_key = key_store
    assert read_key(directory) is None
    assert authorized(original, old_key)

    key = rotate_key(directory)
    raw = (directory / "config.json").read_text()
    saved = json.loads(raw)
    assert read_key(directory) == key
    assert key not in raw
    assert authorized(saved, key)
    assert not authorized(saved, old_key)
    assert {k: saved[k] for k in original if k != "token_hash"} == {
        k: original[k] for k in original if k != "token_hash"
    }


def test_reject_saved_key_when_it_disagrees_with_verifier(key_store):
    directory, config, key = key_store
    protect_key(config, key)
    config["token_hash"] = "different verifier"
    atomic_json(directory / "config.json", config)
    with pytest.raises(RuntimeError, match="could not recover"):
        read_key(directory)
