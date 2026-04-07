"""Parse nexmon_csi UDP payload (BCM43455c0 int16 IQ, post-#256 header)."""

from __future__ import annotations

import struct
from dataclasses import dataclass

import numpy as np

MAGIC = 0x1111
HEADER_SIZE = 16  # bytes before CSI IQ data
VALID_SUBCOUNTS = (64, 128, 256)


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
    """
    Parse raw UDP payload from nexmon_csi.

    Layout: 2 magic (0x1111), 6 MAC, 2 seq, 2 core/ss, 2 chanspec, 2 chip,
    then n_sub * 4 bytes interleaved int16 real, imag.
    """
    if len(data) < HEADER_SIZE + 8:
        raise ValueError(f"payload too short: {len(data)} bytes")

    magic, = struct.unpack_from("<H", data, 0)
    if magic != MAGIC:
        raise ValueError(f"bad magic 0x{magic:04x}, expected 0x{MAGIC:04x}")

    mac = data[2:8]
    frame_seq, core_ss, chanspec, chip_version = struct.unpack_from("<HHHH", data, 8)
    core = core_ss & 0x7
    spatial_stream = (core_ss >> 3) & 0x7

    iq_bytes = data[HEADER_SIZE:]
    if len(iq_bytes) % 4 != 0:
        raise ValueError("CSI section length must be multiple of 4")

    n_sub = len(iq_bytes) // 4
    if n_sub not in VALID_SUBCOUNTS:
        # Still parse; some captures may use nonstandard widths
        pass

    raw = np.frombuffer(iq_bytes, dtype=np.int16).reshape(-1, 2)
    real = raw[:, 0].astype(np.float64)
    imag = raw[:, 1].astype(np.float64)
    csi_complex = real + 1j * imag

    return CSIPacket(
        mac=mac,
        frame_seq=frame_seq,
        core=core,
        spatial_stream=spatial_stream,
        chanspec=chanspec,
        chip_version=chip_version,
        csi_complex=csi_complex,
    )
