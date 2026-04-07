"""Record CSI amplitudes to .npz for training."""

from __future__ import annotations

import argparse
import socket
import time
from pathlib import Path

import numpy as np

from tebp.ingest.udp import UDPCSIReceiver


def record_session(
    host: str,
    port: int,
    duration_s: float,
    output: Path,
) -> None:
    recv = UDPCSIReceiver(host=host, port=port, timeout=1.0)
    amps: list[np.ndarray] = []
    ts: list[float] = []
    t_end = time.monotonic() + duration_s
    print(f"Recording for {duration_s}s on {host}:{port} → {output}")
    try:
        while time.monotonic() < t_end:
            try:
                pkt = recv.recv_one()
            except socket.timeout:
                continue
            except OSError:
                break
            amps.append(pkt.amplitudes.copy())
            ts.append(time.time())
    finally:
        recv.close()

    if not amps:
        raise SystemExit("No packets captured; check UDP forward and nexmon setup")

    output = Path(output)
    output.parent.mkdir(parents=True, exist_ok=True)
    amplitudes = np.stack(amps, axis=0)
    timestamps = np.array(ts, dtype=np.float64)
    np.savez_compressed(output, amplitudes=amplitudes, timestamps=timestamps)
    print(f"Saved {amplitudes.shape[0]} frames, shape {amplitudes.shape} → {output}")


def main() -> None:
    p = argparse.ArgumentParser(description="Record nexmon CSI UDP to .npz")
    p.add_argument("--host", default="0.0.0.0", help="Bind address")
    p.add_argument("--port", type=int, default=5500)
    p.add_argument("--duration", type=float, default=60.0, help="Seconds")
    p.add_argument(
        "--output",
        type=Path,
        required=True,
        help="Output .npz path (e.g. data/train/standing/run01.npz)",
    )
    args = p.parse_args()
    record_session(args.host, args.port, args.duration, args.output)


if __name__ == "__main__":
    main()
