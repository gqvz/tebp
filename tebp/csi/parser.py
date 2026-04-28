"""Parse nexmon_csi UDP payload (BCM43455c0 int16 IQ)."""

from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

MAGIC = 0x1111
HEADER_SIZE = 18


@dataclass(frozen=True)
class CSIPacket:
    """One CSI UDP payload from nexmon_csi."""

    mac: bytes
    frame_seq: int
    core: int
    spatial_stream: int
    chanspec: int
    chip_version: int
    csi_complex: np.ndarray  # shape (n_sub,), complex128

    @property
    def amplitudes(self) -> np.ndarray:
        return np.abs(self.csi_complex).astype(np.float64)


def parse_udp_payload(data: bytes) -> CSIPacket:
    """Parse a single nexmon_csi UDP datagram into a CSIPacket.

    Layout (post PR #256): ``uint16 magic`` (0x1111), ``int8 rssi``,
    ``uint8 fc``, ``uint8 SrcMac[6]``, ``uint16 seqCnt``, ``uint16 csiconf``
    (core/NSS in low bits), ``uint16 chanspec``, ``uint16 chip``, then int16
    I/Q pairs.
    """
    if len(data) < HEADER_SIZE + 8:
        raise ValueError(f"payload too short: {len(data)} bytes")

    (magic,) = struct.unpack_from("<H", data, 0)
    if magic != MAGIC:
        raise ValueError(f"bad magic 0x{magic:04x}, expected 0x{MAGIC:04x}")

    mac = data[4:10]
    frame_seq, core_ss, chanspec, chip_version = struct.unpack_from("<HHHH", data, 10)
    core = core_ss & 0x7
    spatial_stream = (core_ss >> 3) & 0x7

    iq_bytes = data[HEADER_SIZE:]
    if len(iq_bytes) % 4 != 0:
        raise ValueError("CSI section length must be multiple of 4")

    raw = np.frombuffer(iq_bytes, dtype=np.int16).reshape(-1, 2)
    csi_complex = raw[:, 0].astype(np.float64) + 1j * raw[:, 1].astype(np.float64)

    return CSIPacket(
        mac=mac,
        frame_seq=frame_seq,
        core=core,
        spatial_stream=spatial_stream,
        chanspec=chanspec,
        chip_version=chip_version,
        csi_complex=csi_complex,
    )
