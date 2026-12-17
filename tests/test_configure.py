from types import SimpleNamespace

import pytest

from audio_bridge import __main__, pairing
from audio_bridge.config import atomic_json, new_config
from audio_bridge.locking import HostLock


@pytest.fixture
def installed(tmp_path, monkeypatch):
    values = dict(HostIp="192.168.50.20", HostDns="intercom.home.arpa", HostName="Host", Port=8443)
    config, _ = new_config("Host", 8443, values["HostIp"])
    config["dns_names"] = [values["HostDns"]]
    atomic_json(tmp_path / "config.json", config)
    monkeypatch.setattr(pairing, "installed_owner_settings", lambda: values)
    return SimpleNamespace(directory=tmp_path), values


def test_configure_shows_urls_while_host_is_running(installed, monkeypatch, capsys):
    args, _ = installed
    monkeypatch.setattr("builtins.input", lambda _: "")
    with HostLock(args.directory):
        __main__.configure(args)
    output = capsys.readouterr().out
    assert "https://192.168.50.20:8443" in output
    assert "https://intercom.home.arpa:8443" in output


def test_configure_requires_stopped_host_for_changes(installed):
    args, values = installed
    values["Port"] = 8444
    with HostLock(args.directory), pytest.raises(RuntimeError, match="Stop the Mintline Audio"):
        __main__.configure(args)


def test_configure_keeps_certificate_when_only_port_changes(installed, monkeypatch):
    args, values = installed
    values["Port"] = 8444
    monkeypatch.setattr("builtins.input", lambda _: "YES")
    monkeypatch.setattr(__main__, "generate", lambda *_: pytest.fail("Certificate renewed"))
    prior = __main__.load_config(args.directory)
    __main__.configure(args)
    assert __main__.load_config(args.directory) == {**prior, "port": 8444}


def test_configure_first_install_passes_dns_to_setup(installed, monkeypatch):
    args, _ = installed
    (args.directory / "config.json").unlink()
    monkeypatch.setattr("builtins.input", lambda _: "")

    def setup(options, *, show_key):
        assert (options.host_ip, options.name, options.port) == ("192.168.50.20", "Host", 8443)
        assert options.dns_name == ["intercom.home.arpa"]
        assert not show_key

    monkeypatch.setattr(__main__, "setup", setup)
    __main__.configure(args)
