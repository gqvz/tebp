"""Auto-labeled CSI capture: laptop camera + MediaPipe Pose drives the label.

Runs CSI ingest (UDP 5500) and the camera in parallel. For every camera
frame, MediaPipe Pose estimates landmarks; a small rule-based classifier
emits one of ``standing`` / ``walking`` / ``waving`` (or ``None`` if no person
is visible). Each incoming CSI packet is tagged with the *current* camera
label and bucketed into a per-class buffer. On exit (press ``q``) every
non-empty bucket is written to ``data/train/<class>/auto_<timestamp>.npz``
in the same format as ``tebp.tools.record``.

Requires the ``camera`` optional extras (``mediapipe``, ``opencv-python``).
Install with::

    uv sync --extra camera
"""

from __future__ import annotations

import argparse
import socket
import threading
import time
import urllib.request
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

import numpy as np

try:
    import cv2
    import mediapipe as mp
    from mediapipe.tasks import python as mp_python
    from mediapipe.tasks.python import vision as mp_vision
except ImportError as e:  # pragma: no cover
    raise SystemExit(
        "tebp-auto-record needs the 'camera' extras. Install with:\n"
        "    uv sync --extra camera\n"
        f"(import error: {e})"
    )

from tebp.ingest.udp import UDPCSIReceiver


CLASSES: tuple[str, ...] = ("standing", "walking", "waving")

# MediaPipe Pose landmark indices
_L_SHOULDER, _R_SHOULDER = 11, 12
_L_ELBOW, _R_ELBOW = 13, 14
_L_WRIST, _R_WRIST = 15, 16
_L_HIP, _R_HIP = 23, 24
_L_KNEE, _R_KNEE = 25, 26
_L_ANKLE, _R_ANKLE = 27, 28

# Pose landmarker model (lite, ~6 MB)
_POSE_MODEL_URL = (
    "https://storage.googleapis.com/mediapipe-models/pose_landmarker/"
    "pose_landmarker_lite/float16/latest/pose_landmarker_lite.task"
)


def _ensure_pose_model() -> Path:
    cache_dir = Path.home() / ".cache" / "tebp"
    cache_dir.mkdir(parents=True, exist_ok=True)
    path = cache_dir / "pose_landmarker_lite.task"
    if not path.exists() or path.stat().st_size < 100_000:
        print(f"downloading pose model -> {path}")
        urllib.request.urlretrieve(_POSE_MODEL_URL, path)
    return path


_SKELETON_EDGES: tuple[tuple[int, int], ...] = (
    (_L_SHOULDER, _R_SHOULDER),
    (_L_SHOULDER, _L_ELBOW), (_L_ELBOW, _L_WRIST),
    (_R_SHOULDER, _R_ELBOW), (_R_ELBOW, _R_WRIST),
    (_L_SHOULDER, _L_HIP), (_R_SHOULDER, _R_HIP), (_L_HIP, _R_HIP),
    (_L_HIP, _L_KNEE), (_L_KNEE, _L_ANKLE),
    (_R_HIP, _R_KNEE), (_R_KNEE, _R_ANKLE),
)


@dataclass
class State:
    lock: threading.Lock = field(default_factory=threading.Lock)
    stop: threading.Event = field(default_factory=threading.Event)
    current_label: Optional[str] = None
    current_conf: float = 0.0
    amps: dict[str, list[np.ndarray]] = field(default_factory=lambda: defaultdict(list))
    ts: dict[str, list[float]] = field(default_factory=lambda: defaultdict(list))
    csi_per_class: dict[str, int] = field(default_factory=lambda: defaultdict(int))
    csi_total: int = 0
    csi_dropped: int = 0
    min_conf: float = 0.4


class PoseLabeler:
    """MediaPipe Pose (Tasks API) + rule-based classifier over a short rolling window."""

    def __init__(self, history_seconds: float = 0.8) -> None:
        model_path = _ensure_pose_model()
        opts = mp_vision.PoseLandmarkerOptions(
            base_options=mp_python.BaseOptions(model_asset_path=str(model_path)),
            running_mode=mp_vision.RunningMode.VIDEO,
            num_poses=1,
        )
        self._lm = mp_vision.PoseLandmarker.create_from_options(opts)
        self._history: deque[tuple[float, dict]] = deque()
        self._history_seconds = history_seconds
        self._last_landmarks: Optional[list] = None
        self._t0 = time.time()

    def close(self) -> None:
        self._lm.close()

    def update(
        self, frame_bgr: np.ndarray, ts: float
    ) -> tuple[Optional[str], float]:
        rgb = cv2.cvtColor(frame_bgr, cv2.COLOR_BGR2RGB)
        mp_image = mp.Image(image_format=mp.ImageFormat.SRGB, data=rgb)
        ts_ms = max(0, int((ts - self._t0) * 1000))
        result = self._lm.detect_for_video(mp_image, ts_ms)
        if not result.pose_landmarks:
            self._last_landmarks = None
            self._history.clear()
            return None, 0.0

        landmarks = result.pose_landmarks[0]
        self._last_landmarks = landmarks
        h, w = frame_bgr.shape[:2]

        def pt(idx: int) -> tuple[np.ndarray, float]:
            lm = landmarks[idx]
            return np.array([lm.x * w, lm.y * h], dtype=np.float64), float(lm.visibility)

        l_sh, l_sh_v = pt(_L_SHOULDER)
        r_sh, r_sh_v = pt(_R_SHOULDER)
        if min(l_sh_v, r_sh_v) < 0.5:
            return None, 0.0

        l_wr, l_wr_v = pt(_L_WRIST)
        r_wr, r_wr_v = pt(_R_WRIST)
        l_hp, _ = pt(_L_HIP)
        r_hp, _ = pt(_R_HIP)
        l_an, _ = pt(_L_ANKLE)
        r_an, _ = pt(_R_ANKLE)

        snap = {
            "shoulder_y": (l_sh[1] + r_sh[1]) / 2,
            "shoulder_w": max(float(np.linalg.norm(l_sh - r_sh)), 1.0),
            "hip": (l_hp + r_hp) / 2,
            "ankle": (l_an + r_an) / 2,
            "l_wr": l_wr,
            "l_wr_v": l_wr_v,
            "r_wr": r_wr,
            "r_wr_v": r_wr_v,
        }
        self._history.append((ts, snap))
        while self._history and (ts - self._history[0][0]) > self._history_seconds:
            self._history.popleft()

        if len(self._history) < 4:
            return None, 0.0
        return self._classify()

    def _classify(self) -> tuple[Optional[str], float]:
        snaps = [s for _, s in self._history]
        sw = snaps[-1]["shoulder_w"]

        wrist_above = 0
        wrist_motion = 0.0
        last_wr: Optional[np.ndarray] = None
        for s in snaps:
            wr: Optional[np.ndarray] = None
            if s["l_wr_v"] > 0.5 and s["l_wr"][1] < s["shoulder_y"]:
                wrist_above += 1
                wr = s["l_wr"]
            elif s["r_wr_v"] > 0.5 and s["r_wr"][1] < s["shoulder_y"]:
                wrist_above += 1
                wr = s["r_wr"]
            if wr is not None and last_wr is not None:
                wrist_motion += float(abs(wr[0] - last_wr[0])) / sw
            if wr is not None:
                last_wr = wr
        wave_frac = wrist_above / len(snaps)

        hip_drift = float(abs(snaps[-1]["hip"][0] - snaps[0]["hip"][0])) / sw
        ankle_y_var = float(np.var([s["ankle"][1] for s in snaps])) / (sw**2)

        if wave_frac > 0.35 and wrist_motion > 0.5:
            return "waving", float(min(1.0, wrist_motion))
        if hip_drift > 0.18 or ankle_y_var > 0.004:
            return "walking", float(min(1.0, hip_drift + ankle_y_var * 25))
        return "standing", float(max(0.0, 1.0 - max(wave_frac, hip_drift)))

    def draw_landmarks(self, frame: np.ndarray) -> None:
        if self._last_landmarks is None:
            return
        h, w = frame.shape[:2]
        pts: dict[int, tuple[int, int]] = {}
        for i, lm in enumerate(self._last_landmarks):
            if lm.visibility > 0.4:
                pts[i] = (int(lm.x * w), int(lm.y * h))
        for a, b in _SKELETON_EDGES:
            if a in pts and b in pts:
                cv2.line(frame, pts[a], pts[b], (0, 255, 0), 2, cv2.LINE_AA)
        for p in pts.values():
            cv2.circle(frame, p, 4, (0, 0, 255), -1, cv2.LINE_AA)


def csi_worker(host: str, port: int, state: State) -> None:
    try:
        recv = UDPCSIReceiver(host=host, port=port, timeout=0.5)
    except OSError as e:
        print(f"[csi] bind failed on {host}:{port}: {e}")
        return
    try:
        while not state.stop.is_set():
            try:
                pkt = recv.recv_one()
            except socket.timeout:
                continue
            except OSError:
                break
            ts = time.time()
            with state.lock:
                state.csi_total += 1
                lbl = state.current_label
                conf = state.current_conf
                if lbl is None or conf < state.min_conf or lbl not in CLASSES:
                    state.csi_dropped += 1
                    continue
                state.amps[lbl].append(pkt.amplitudes.copy())
                state.ts[lbl].append(ts)
                state.csi_per_class[lbl] += 1
    finally:
        recv.close()


def _draw_overlay(
    frame: np.ndarray, state: State, label: Optional[str], conf: float
) -> None:
    color = (0, 255, 0) if label in CLASSES else (0, 200, 255)
    cv2.putText(
        frame,
        f"{(label or 'no person').upper()}  conf={conf:.2f}",
        (12, 36),
        cv2.FONT_HERSHEY_SIMPLEX,
        1.0,
        color,
        2,
        cv2.LINE_AA,
    )
    with state.lock:
        cnt = dict(state.csi_per_class)
        total = state.csi_total
        dropped = state.csi_dropped
    y = 70
    for c in CLASSES:
        cv2.putText(
            frame,
            f"{c}: {cnt.get(c, 0)}",
            (12, y),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.65,
            (255, 255, 255),
            2,
            cv2.LINE_AA,
        )
        y += 28
    cv2.putText(
        frame,
        f"csi total={total} dropped={dropped}",
        (12, y),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (200, 200, 200),
        1,
        cv2.LINE_AA,
    )
    cv2.putText(
        frame,
        "press 'q' to stop and save",
        (12, frame.shape[0] - 14),
        cv2.FONT_HERSHEY_SIMPLEX,
        0.55,
        (200, 200, 200),
        1,
        cv2.LINE_AA,
    )


def _dump(state: State, data_dir: Path) -> int:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    saved = 0
    for cls in CLASSES:
        amps = state.amps.get(cls, [])
        tss = state.ts.get(cls, [])
        if not amps:
            continue
        # CSI subcarrier width should be constant per session, but be defensive.
        w = min(a.shape[0] for a in amps)
        amp_arr = np.stack([a[:w] for a in amps], axis=0)
        ts_arr = np.array(tss, dtype=np.float64)
        out_dir = data_dir / cls
        out_dir.mkdir(parents=True, exist_ok=True)
        out = out_dir / f"auto_{stamp}.npz"
        np.savez_compressed(out, amplitudes=amp_arr, timestamps=ts_arr)
        print(f"saved {cls}: {amp_arr.shape} -> {out}")
        saved += 1
    return saved


def main() -> None:
    ap = argparse.ArgumentParser(
        description="Camera-labeled CSI recording (standing/walking/waving)"
    )
    ap.add_argument("--csi-host", default="0.0.0.0")
    ap.add_argument("--csi-port", type=int, default=5500)
    ap.add_argument("--camera", type=int, default=0, help="cv2.VideoCapture index")
    ap.add_argument("--data-dir", type=Path, default=Path("data/train"))
    ap.add_argument(
        "--min-conf",
        type=float,
        default=0.4,
        help="Drop CSI frames with pose label confidence below this",
    )
    args = ap.parse_args()

    state = State()
    state.min_conf = args.min_conf

    csi_t = threading.Thread(
        target=csi_worker,
        args=(args.csi_host, args.csi_port, state),
        daemon=True,
    )
    csi_t.start()

    cap = cv2.VideoCapture(args.camera)
    if not cap.isOpened():
        state.stop.set()
        raise SystemExit(f"Failed to open camera {args.camera}")

    labeler = PoseLabeler()
    print(
        f"camera={args.camera} csi=udp://{args.csi_host}:{args.csi_port} "
        f"-> {args.data_dir}"
    )
    try:
        while True:
            ok, frame = cap.read()
            if not ok:
                continue
            frame = cv2.flip(frame, 1)  # mirror for natural feedback
            ts = time.time()
            label, conf = labeler.update(frame, ts)
            with state.lock:
                state.current_label = label
                state.current_conf = conf
            labeler.draw_landmarks(frame)
            _draw_overlay(frame, state, label, conf)
            cv2.imshow("tebp auto-record", frame)
            if (cv2.waitKey(1) & 0xFF) == ord("q"):
                break
    finally:
        state.stop.set()
        cap.release()
        cv2.destroyAllWindows()
        labeler.close()
        csi_t.join(timeout=2.0)

    saved = _dump(state, args.data_dir)
    print(
        f"csi total={state.csi_total} "
        f"dropped(no_label/low_conf)={state.csi_dropped} classes_saved={saved}"
    )


if __name__ == "__main__":
    main()
