"""Time-window features for CSI amplitude matrices."""

from __future__ import annotations

import numpy as np
from scipy.fft import rfft, rfftfreq

from tebp.csi.parser import CSIPacket

# Must match compute_features() length
FEATURE_DIM = 12


def amplitudes_from_packet(pkt: CSIPacket) -> np.ndarray:
    return pkt.amplitudes


def compute_features(
    amp_window: np.ndarray,
    fft_bins: int = 64,
    nominal_hz: float = 50.0,
) -> np.ndarray:
    """
    Build a fixed-length feature vector from amplitude window (T, N_sub).

    Uses summary statistics and band energies on the spatial mean trace,
    resampled to fft_bins points for a rough spectral signature.
    """
    if amp_window.ndim != 2:
        raise ValueError("amp_window must be 2-D (time, subcarrier)")
    t, n_sub = amp_window.shape
    if t < 2:
        return np.zeros(FEATURE_DIM, dtype=np.float64)

    mean_trace = np.mean(amp_window, axis=1)
    spatial_std = np.std(amp_window, axis=0)

    feats: list[float] = [
        float(np.mean(amp_window)),
        float(np.std(amp_window)),
        float(np.mean(spatial_std)),
        float(np.std(spatial_std)),
        float(np.std(mean_trace)),
        float(np.var(np.diff(mean_trace))),
        float(np.ptp(mean_trace)),
    ]

    # Resample mean trace for FFT-based features
    x = np.linspace(0, 1, t)
    xi = np.linspace(0, 1, fft_bins)
    resampled = np.interp(xi, x, mean_trace)
    resampled -= np.mean(resampled)
    spec = np.abs(rfft(resampled))
    freqs = rfftfreq(fft_bins, d=1.0 / nominal_hz)
    # Band energy ratios (Hz)
    def band_mask(lo: float, hi: float) -> np.ndarray:
        return (freqs >= lo) & (freqs < hi)

    total_e = float(np.sum(spec**2) + 1e-12)
    for lo, hi in ((0.0, 1.0), (1.0, 3.0), (3.0, 10.0), (10.0, 25.0)):
        m = band_mask(lo, hi)
        feats.append(float(np.sum(spec[m] ** 2) / total_e))

    # Subcarrier contrast: top vs bottom quartile mean amplitude (last frame)
    last = amp_window[-1]
    q1, q3 = np.percentile(last, [25, 75])
    feats.append(float(np.mean(last[last >= q3]) - np.mean(last[last <= q1]) + 1e-9))

    out = np.array(feats, dtype=np.float64)
    out = np.nan_to_num(out, nan=0.0, posinf=0.0, neginf=0.0)
    return out


def feature_dim() -> int:
    """Dimensionality of compute_features output (for tests)."""
    return FEATURE_DIM
