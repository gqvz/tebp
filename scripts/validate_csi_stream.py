#!/usr/bin/env python3
"""
Receive Nexmon CSI UDP (port 5500), parse with tebp, and report rate + IQ health.

Detects degenerate streams (all-zero or near-zero IQ) like misconfigured nexutil iovar 500.
Run from repo root:  python scripts/validate_csi_stream.py
Or:  PYTHONPATH=. python scripts/validate_csi_stream.py --seconds 10
"""
from __future__ import annotations

import argparse
import socket
import sys
import time
from pathlib import Path


def _ensure_tebp_path() -> None:
    root = Path(__file__).resolve().parents[1]
    if str(root) not in sys.path:
        sys.path.insert(0, str(root))


def main() -> None:
    _ensure_tebp_path()
    from tebp.csi.parser import parse_udp_payload

    ap = argparse.ArgumentParser(description="Validate live Nexmon CSI UDP stream")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=5500)
    ap.add_argument("--seconds", type=float, default=8.0)
    ap.add_argument(
        "--min-peak-amp",
        type=float,
        default=1e-3,
        help="Packets with max(|CSI|) below this count as zero-ish (broken extractor)",
    )
    args = ap.parse_args()

    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    sock.bind((args.host, args.port))

    ok = 0
    bad_magic = 0
    parse_err = 0
    zeroish = 0
    peak_max = 0.0
    t_end = time.monotonic() + args.seconds

    while time.monotonic() < t_end:
        sock.settimeout(max(0.05, min(0.5, t_end - time.monotonic())))
        try:
            data, addr = sock.recvfrom(65535)
        except socket.timeout:
            continue
        if len(data) < 2 or data[0:2] != b"\x11\x11":
            bad_magic += 1
            continue
        try:
            pkt = parse_udp_payload(data)
        except ValueError as e:
            parse_err += 1
            if parse_err <= 3:
                print(f"parse skip: {e}", file=sys.stderr)
            continue
        ok += 1
        pmax = float(pkt.amplitudes.max())
        peak_max = max(peak_max, pmax)
        if pmax < args.min_peak_amp:
            zeroish += 1

    elapsed = args.seconds
    print(
        f"Received {ok} valid CSI packets in ~{args.seconds:.1f}s "
        f"({ok / elapsed:.1f}/s) from bind {args.host}:{args.port}"
    )
    print(f"  bad_magic={bad_magic} parse_err={parse_err} zeroish_peak(<{args.min_peak_amp})={zeroish}")
    print(f"  global max amplitude across packets: {peak_max:.6g}")
    if ok == 0:
        print("FAIL: no CSI — check nexmon-csi-reapply / nexutil iovar 500, forwarder, firewall.", file=sys.stderr)
        sys.exit(2)
    if zeroish > ok * 0.95:
        print(
            "FAIL: almost all packets have near-zero CSI — nexmon iovar 500 / extractor likely broken "
            "(see Fixing Nexmon CSI Driver.md).",
            file=sys.stderr,
        )
        sys.exit(3)
    if peak_max < args.min_peak_amp:
        print("FAIL: CSI amplitudes never exceed min threshold.", file=sys.stderr)
        sys.exit(4)
    print("OK: CSI IQ looks non-degenerate.")


if __name__ == "__main__":
    main()
