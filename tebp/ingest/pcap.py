"""Extract nexmon CSI UDP payloads from a pcap (IPv4 UDP dst port 5500)."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, Union

import dpkt

from tebp.csi.parser import CSIPacket, parse_udp_payload


def iter_csi_from_pcap(path: Union[str, Path]) -> Iterator[CSIPacket]:
    """
    Yield CSIPacket for each UDP payload to port 5500 in an Ethernet pcap.

    Skips malformed packets.
    """
    path = Path(path)
    with path.open("rb") as f:
        r = dpkt.pcap.Reader(f)
        for _ts, buf in r:
            try:
                eth = dpkt.ethernet.Ethernet(buf)
            except dpkt.dpkt.NeedData:
                continue
            if not isinstance(eth.data, dpkt.ip.IP):
                continue
            ip = eth.data
            if not isinstance(ip.data, dpkt.udp.UDP):
                continue
            udp = ip.data
            if udp.dport != 5500 and udp.sport != 5500:
                continue
            # nexmon typically sends to broadcast; match dst port
            payload = udp.data
            if not payload:
                continue
            try:
                yield parse_udp_payload(payload)
            except ValueError:
                continue
