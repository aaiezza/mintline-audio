import ipaddress
import json

from cryptography import x509
from cryptography.x509.oid import ExtendedKeyUsageOID

from audio_bridge.certificates import generate
from audio_bridge.config import new_config
from audio_bridge.discovery import LanRegistry


def test_discovery_uses_packet_source_address_and_expires_peers():
    config, _ = new_config("Local", 8443, "192.168.1.4")
    registry = LanRegistry(config)
    packet = dict(
        service="mintline-audio-v1",
        id="other",
        name="Other host",
        port=8443,
        url="https://malicious.example",
    )
    registry.datagram_received(json.dumps(packet).encode(), ("192.168.1.5", 45823))
    assert registry.servers()[0]["url"] == "https://192.168.1.5:8443"
    registry.peers["other"]["expires"] = 0
    assert registry.servers() == []


def test_discovery_ignores_malformed_or_public_sources():
    config, _ = new_config("Local", 8443, "192.168.1.4")
    registry = LanRegistry(config)
    for packet in [b"x", b"null", b"[]", b"x" * 1025, b'{"port":true}']:
        registry.datagram_received(packet, ("192.168.1.5", 1))
    packet = json.dumps(dict(service="mintline-audio-v1", id="x", name="x", port=8443)).encode()
    registry.datagram_received(packet, ("8.8.8.8", 1))
    assert not registry.servers()


def test_certificate_chain_ip_sans_and_no_retained_ca_key(tmp_path):
    generate(tmp_path, "192.168.1.5")
    root = x509.load_der_x509_certificate((tmp_path / "iphone-root-ca.cer").read_bytes())
    leaf = x509.load_pem_x509_certificate((tmp_path / "server.pem").read_bytes())
    leaf.verify_directly_issued_by(root)
    sans = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert ipaddress.ip_address("192.168.1.5") in sans.get_values_for_type(x509.IPAddress)
    assert root.extensions.get_extension_for_class(x509.BasicConstraints).value.ca
    assert (
        ExtendedKeyUsageOID.SERVER_AUTH
        in leaf.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    )
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "iphone-root-ca.cer",
        "server-key.pem",
        "server.pem",
    ]


def test_lan_dns_alias_is_in_the_certificate(tmp_path):
    generate(tmp_path, "192.168.50.20", ["intercom.home.arpa"])
    leaf = x509.load_pem_x509_certificate((tmp_path / "server.pem").read_bytes())
    sans = leaf.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert "intercom.home.arpa" in sans.get_values_for_type(x509.DNSName)
    assert ipaddress.ip_address("192.168.50.20") in sans.get_values_for_type(x509.IPAddress)
