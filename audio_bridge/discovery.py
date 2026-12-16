"""LAN discovery is a replaceable registry, not an authority or authentication service."""

from __future__ import annotations

import asyncio
import ipaddress
import json
import logging
import socket
import time

PORT = 45823
GROUP = "239.255.45.83"
log = logging.getLogger(__name__)


class LanRegistry(asyncio.DatagramProtocol):
    def __init__(self, config):
        self.config = config
        self.peers = {}
        self.transport = None
        self.task = None

    async def start(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            sock.bind(("", PORT))
            sock.setsockopt(
                socket.IPPROTO_IP,
                socket.IP_ADD_MEMBERSHIP,
                socket.inet_aton(GROUP) + socket.inet_aton(self.config["host_ip"]),
            )
            sock.setsockopt(
                socket.IPPROTO_IP, socket.IP_MULTICAST_IF, socket.inet_aton(self.config["host_ip"])
            )
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.setblocking(False)
            self.transport, _ = await asyncio.get_running_loop().create_datagram_endpoint(
                lambda: self, sock=sock
            )
        except OSError:
            sock.close()
            log.exception("LAN discovery unavailable; use the host's HTTPS URL directly")
            return
        self.task = asyncio.create_task(self._announce())

    async def _announce(self):
        packet = json.dumps(
            {
                "service": "mintline-audio-v1",
                "id": self.config["id"],
                "name": self.config["name"],
                "port": self.config["port"],
            }
        ).encode()
        while True:
            self.transport.sendto(packet, (GROUP, PORT))
            await asyncio.sleep(3)

    def datagram_received(self, data, addr):
        if len(data) > 1024:
            return
        try:
            value = json.loads(data)
            if (
                not isinstance(value, dict)
                or value.get("service") != "mintline-audio-v1"
                or type(value.get("port")) is not int
                or not 1 <= value["port"] <= 65535
                or not isinstance(value.get("id"), str)
                or len(value["id"]) > 64
                or not isinstance(value.get("name"), str)
                or len(value["name"]) > 80
            ):
                return
            address = ipaddress.ip_address(addr[0])
            if not address.is_private:
                return
            now = time.monotonic()
            self.peers = {key: item for key, item in self.peers.items() if item["expires"] > now}
            if len(self.peers) < 128 or value["id"] in self.peers:
                self.peers[value["id"]] = dict(
                    id=value["id"],
                    name=value["name"],
                    url=f"https://{address}:{value['port']}",
                    expires=now + 12,
                )
        except (ValueError, TypeError):
            pass

    def servers(self):
        return [
            {key: value for key, value in item.items() if key != "expires"}
            for item in self.peers.values()
            if item["expires"] > time.monotonic() and item["id"] != self.config["id"]
        ]

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
        if self.transport:
            self.transport.close()
