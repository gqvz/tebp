"""Sliding-window inference with probability smoothing."""

from __future__ import annotations

from collections import deque
from pathlib import Path
from typing import Deque, List, Optional, Tuple

import joblib
import numpy as np

from tebp.features.extract import compute_features


class SmoothedHARClassifier:
    """
    Maintains a rolling buffer of per-frame amplitudes; predicts activity
    with exponential smoothing over class probabilities.
    """

    def __init__(
        self,
        model_path: Path,
        smooth_alpha: float = 0.35,
    ) -> None:
        bundle = joblib.load(model_path)
        self._clf = bundle["classifier"]
        self._le = bundle["label_encoder"]
        self._window_size: int = int(bundle["window_size"])
        self._classes: List[str] = list(bundle["class_names"])
        self._smooth_alpha = smooth_alpha
        self._buffer: Deque[np.ndarray] = deque(maxlen=self._window_size * 4)
        self._ema_probs: Optional[np.ndarray] = None

    @property
    def window_size(self) -> int:
        return self._window_size

    @property
    def classes(self) -> List[str]:
        return self._classes

    def reset(self) -> None:
        self._buffer.clear()
        self._ema_probs = None

    def push_amplitudes(self, amp: np.ndarray) -> None:
        """Append one frame (n_sub,) amplitudes."""
        self._buffer.append(np.asarray(amp, dtype=np.float64).ravel())

    def predict(self) -> Tuple[str, float, np.ndarray]:
        """
        Return (label, confidence, class_probs) using last window_size frames.
        If buffer not full, returns ('—', 0.0, uniform).
        """
        n = len(self._buffer)
        if n < self._window_size:
            u = np.ones(len(self._classes)) / len(self._classes)
            return "—", 0.0, u

        win = np.stack(list(self._buffer)[-self._window_size :], axis=0)
        feat = compute_features(win).reshape(1, -1)
        probs = self._clf.predict_proba(feat)[0]

        if self._ema_probs is None or self._ema_probs.shape != probs.shape:
            self._ema_probs = probs.copy()
        else:
            a = self._smooth_alpha
            self._ema_probs = a * probs + (1.0 - a) * self._ema_probs

        p = self._ema_probs
        idx = int(np.argmax(p))
        label = self._classes[idx]
        conf = float(p[idx])
        return label, conf, p.copy()
