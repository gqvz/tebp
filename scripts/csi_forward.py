#!/usr/bin/env python3
"""Forward Nexmon CSI UDP (default port 5500) to a remote host.

Precedence: CSI_FORWARD_DEST_IP / CSI_FORWARD_DEST_PORT (env) > argv > defaults.
Use on the Pi with systemd instead of socat UDP-RECVFROM,fork (fork-per-packet is slow).

Large socket buffers reduce kernel drops when CSI bursts faster than the LAN path.
"""
from __future__ import annotations

import os
import socket
import sys

LISTEN_PORT = int(os.environ.get("CSI_FORWARD_LISTEN_PORT", "5500"))
DEFAULT_HOST = "192.168.1.5"
DEFAULT_PORT = 5500
# ~8 MiB each direction; override with CSI_FORWARD_RCVBUF / CSI_FORWARD_SNDBUF (bytes)
RCVBUF = int(os.environ.get("CSI_FORWARD_RCVBUF", str(8 * 1024 * 1024)))
SNDBUF = int(os.environ.get("CSI_FORWARD_SNDBUF", str(8 * 1024 * 1024)))
# Optional: only forward if nexmon UDP payload SrcMAC (bytes 4..9) matches, e.g. 78:42:1c:6c:eb:e5
_ONLY_RAW = os.environ.get("CSI_FORWARD_ONLY_MAC", "").strip().replace(":", "").lower()


def _only_mac_bytes() -> bytes | None:
    if not _ONLY_RAW or len(_ONLY_RAW) != 12:
        return None
    try:
        return bytes.fromhex(_ONLY_RAW)
    except ValueError:
        return None


def _dest() -> tuple[str, int]:
    host = os.environ.get("CSI_FORWARD_DEST_IP", "").strip()
    if not host and len(sys.argv) > 1:
        host = sys.argv[1].strip()
    if not host:
        host = DEFAULT_HOST

    if os.environ.get("CSI_FORWARD_DEST_PORT"):
        port = int(os.environ["CSI_FORWARD_DEST_PORT"])
    elif len(sys.argv) > 2:
        port = int(sys.argv[2])
    else:
        port = DEFAULT_PORT
    return host, port


def main() -> None:
    dest_host, dest_port = _dest()
    only_mac = _only_mac_bytes()

    recv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    recv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    recv.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    try:
        recv.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, RCVBUF)
    except OSError:
        pass
    recv.bind(("0.0.0.0", LISTEN_PORT))

    send = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    try:
        send.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, SNDBUF)
    except OSError:
        pass

    count = 0
    filt = f" only_mac={only_mac.hex(':')}" if only_mac else ""
    print(
        f"Forwarding CSI UDP 0.0.0.0:{LISTEN_PORT} -> {dest_host}:{dest_port} "
        f"(rcvbuf={RCVBUF} sndbuf={SNDBUF}){filt}",
        flush=True,
    )
    try:
        while True:
            data, addr = recv.recvfrom(65535)
            if addr[0] == dest_host:
                continue
            if only_mac is not None and (len(data) < 10 or data[4:10] != only_mac):
                continue
            send.sendto(data, (dest_host, dest_port))
            count += 1
            if count % 500 == 0:
                print(f"forwarded {count}", flush=True)
    except KeyboardInterrupt:
        print(f"\nTotal forwarded: {count}")
        sys.exit(0)


if __name__ == "__main__":
    main()
