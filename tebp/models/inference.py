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
        self._n_sub: Optional[int] = None
        self._buffer: Deque[np.ndarray] = deque(maxlen=self._window_size * 4)
        self._ema_probs: Optional[np.ndarray] = None

    @property
    def window_size(self) -> int:
        return self._window_size

    @property
    def classes(self) -> List[str]:
        return self._classes

    @property
    def smooth_alpha(self) -> float:
        return self._smooth_alpha

    @smooth_alpha.setter
    def smooth_alpha(self, value: float) -> None:
        self._smooth_alpha = float(value)

    def reset(self) -> None:
        self._buffer.clear()
        self._n_sub = None
        self._ema_probs = None

    def push_amplitudes(self, amp: np.ndarray) -> None:
        """Append one frame (n_sub,) amplitudes, truncating to a consistent width."""
        arr = np.asarray(amp, dtype=np.float64).ravel()
        if self._n_sub is None:
            self._n_sub = arr.shape[0]
        elif arr.shape[0] != self._n_sub:
            width = min(self._n_sub, arr.shape[0])
            if width != self._n_sub:
                self._n_sub = width
                self._buffer = deque(
                    (f[:width] for f in self._buffer), maxlen=self._buffer.maxlen
                )
            arr = arr[:width]
        self._buffer.append(arr)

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
