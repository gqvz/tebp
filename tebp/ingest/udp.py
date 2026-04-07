"""Receive nexmon_csi UDP datagrams on port 5500 (or custom)."""

from __future__ import annotations

import socket
from typing import Callable, Iterator, Optional

from tebp.csi.parser import CSIPacket, parse_udp_payload


class UDPCSIReceiver:
    """Blocking UDP receiver; yields parsed CSIPacket per datagram."""

    def __init__(
        self,
        host: str = "0.0.0.0",
        port: int = 5500,
        timeout: Optional[float] = None,
    ) -> None:
        self._sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self._sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        self._sock.bind((host, port))
        if timeout is not None:
            self._sock.settimeout(timeout)

    def close(self) -> None:
        self._sock.close()

    def recv_one(self) -> CSIPacket:
        data, _ = self._sock.recvfrom(65535)
        return parse_udp_payload(data)

    def iter_packets(self) -> Iterator[CSIPacket]:
        while True:
            try:
                yield self.recv_one()
            except socket.timeout:
                raise

    def run_forever(self, on_packet: Callable[[CSIPacket], None]) -> None:
        for pkt in self.iter_packets():
            on_packet(pkt)
