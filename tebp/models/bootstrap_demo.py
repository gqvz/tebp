"""Generate synthetic CSI-like windows and train a demo model (no hardware)."""

from __future__ import annotations

import argparse
from pathlib import Path

import numpy as np

from tebp.models.train import train_and_save


def _synth_class(name: str, n_frames: int, n_sub: int, rng: np.random.Generator) -> np.ndarray:
    t = np.arange(n_frames, dtype=np.float64)[:, None]
    s = np.arange(n_sub, dtype=np.float64)[None, :]
    if name == "standing":
        base = 50.0 + rng.normal(0, 0.5, (n_frames, n_sub))
    elif name == "walking":
        slow = np.sin(2 * np.pi * t / 45.0)
        base = 50.0 + 8.0 * slow * np.ones((1, n_sub)) + rng.normal(0, 1.0, (n_frames, n_sub))
    elif name == "waving":
        fast = np.sin(2 * np.pi * t / 12.0)
        base = 50.0 + 12.0 * fast * np.ones((1, n_sub)) + rng.normal(0, 2.0, (n_frames, n_sub))
    else:
        raise ValueError(name)
    return np.clip(base, 1.0, None)


def write_synthetic_dataset(data_dir: Path, seed: int = 0) -> None:
    rng = np.random.default_rng(seed)
    classes = ("standing", "walking", "waving")
    for label in classes:
        d = data_dir / label
        d.mkdir(parents=True, exist_ok=True)
        for i in range(5):
            n_frames = int(rng.integers(200, 400))
            amp = _synth_class(label, n_frames, 64, rng)
            path = d / f"synth_{i:02d}.npz"
            np.savez_compressed(path, amplitudes=amp, timestamps=np.arange(n_frames))


def main() -> None:
    p = argparse.ArgumentParser(description="Create demo data + train har.joblib")
    p.add_argument("--data-dir", type=Path, default=Path("data/train"))
    p.add_argument("--output", type=Path, default=Path("models/har.joblib"))
    p.add_argument("--seed", type=int, default=0)
    args = p.parse_args()
    write_synthetic_dataset(args.data_dir, seed=args.seed)
    train_and_save(args.data_dir, args.output)


if __name__ == "__main__":
    main()
