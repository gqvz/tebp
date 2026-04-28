import numpy as np
import pytest

from tebp.csi.parser import MAGIC, parse_udp_payload
from tebp.features.extract import FEATURE_DIM, compute_features


def _synthetic_payload(n_sub: int = 64) -> bytes:
    import struct

    # Matches nexmon_csi csi_udp_frame: kk1, rssi, fc, SrcMac[6], seqCnt, csiconf, chanspec, chip
    header = struct.pack("<H", MAGIC)
    header += struct.pack("<bB", -1, 2)  # rssi, fc
    header += b"\x01\x02\x03\x04\x05\x06"  # SrcMac
    header += struct.pack("<HHHH", 42, 0x0019, 0x1000, 0x0001)
    iq = np.zeros(n_sub * 2, dtype=np.int16)
    iq[0::2] = 1000
    iq[1::2] = 500
    return header + iq.tobytes()


def test_parse_udp_payload_shape() -> None:
    pkt = parse_udp_payload(_synthetic_payload(64))
    assert pkt.csi_complex.shape == (64,)
    assert pkt.mac == b"\x01\x02\x03\x04\x05\x06"
    assert pkt.frame_seq == 42
    assert pkt.core == 1
    assert pkt.spatial_stream == 3
    np.testing.assert_allclose(pkt.amplitudes[0], np.hypot(1000, 500), rtol=1e-5)


def test_parse_invalid_magic() -> None:
    bad = b"\x00\x00" + _synthetic_payload(64)[2:]
    with pytest.raises(ValueError, match="magic"):
        parse_udp_payload(bad)


def test_compute_features_dim() -> None:
    w = np.random.RandomState(0).randn(40, 64).astype(np.float64) ** 2 * 10
    f = compute_features(w)
    assert f.shape == (FEATURE_DIM,)
    assert np.all(np.isfinite(f))
