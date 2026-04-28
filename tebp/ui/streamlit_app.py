"""Live HAR dashboard: UDP CSI → classifier → label + confidence + plots."""

from __future__ import annotations

import queue
import socket
import threading
from pathlib import Path

import numpy as np
import streamlit as st

from tebp.ingest.udp import UDPCSIReceiver
from tebp.models.inference import SmoothedHARClassifier


def _metrics_from_amp_series(
    amps: list[np.ndarray], max_frames: int = 512
) -> dict[str, np.ndarray] | None:
    """Per-frame scalars sensitive to motion / multipath (not just global mean level)."""
    if len(amps) < 2:
        return None
    tail = amps[-max_frames:]
    n = len(tail)
    mean_a = np.empty(n)
    std_a = np.empty(n)
    rng_a = np.empty(n)
    ptp_a = np.empty(n)
    mad_adj = np.zeros(n)  # mean abs diff vs previous frame (same subcarrier alignment)
    for i, a in enumerate(tail):
        mean_a[i] = float(np.mean(a))
        std_a[i] = float(np.std(a))
        rng_a[i] = float(np.max(a) - np.min(a))
        ptp_a[i] = float(np.percentile(a, 95) - np.percentile(a, 5))
        if i > 0:
            lo = min(tail[i].shape[0], tail[i - 1].shape[0])
            mad_adj[i] = float(np.mean(np.abs(tail[i][:lo] - tail[i - 1][:lo])))
    return {
        "mean_amp": mean_a,
        "spatial_std": std_a,
        "adjacent_mad": mad_adj,
        "min_max_range": rng_a,
        "p95_p5_spread": ptp_a,
    }


def _udp_worker(
    host: str,
    port: int,
    q: queue.Queue,
    stop: threading.Event,
) -> None:
    try:
        recv = UDPCSIReceiver(host=host, port=port, timeout=1.0)
    except OSError as e:
        q.put(("error", str(e)))
        return
    try:
        while not stop.is_set():
            try:
                pkt = recv.recv_one()
            except socket.timeout:
                continue
            try:
                q.put_nowait(("amp", pkt.amplitudes.copy()))
            except queue.Full:
                pass
    finally:
        recv.close()


def main() -> None:
    st.set_page_config(page_title="tebp — WiFi CSI HAR", layout="wide")
    st.title("WiFi CSI activity recognition")
    st.caption("Nexmon CSI UDP (port 5500)")

    with st.sidebar:
        st.header("Connection")
        host = st.text_input("UDP bind host", value="0.0.0.0")
        port = st.number_input("UDP port", min_value=1, max_value=65535, value=5500)
        st.header("Model")
        model_path = st.text_input("Model (.joblib)", value="models/har.joblib")
        smooth = st.slider("Smoothing α", 0.05, 0.95, 0.35, help="Higher = react faster")

    if "pkt_queue" not in st.session_state:
        st.session_state.pkt_queue = queue.Queue(maxsize=2000)
    if "amp_history" not in st.session_state:
        st.session_state.amp_history = []
    if "stop_event" not in st.session_state:
        st.session_state.stop_event = threading.Event()
    if "har" not in st.session_state:
        st.session_state.har = None
    if "listening" not in st.session_state:
        st.session_state.listening = False

    col_a, col_b = st.columns([1, 2])
    with col_a:
        if st.button("Start listening", disabled=st.session_state.listening):
            st.session_state.stop_event.clear()
            st.session_state.pkt_queue = queue.Queue(maxsize=2000)
            t = threading.Thread(
                target=_udp_worker,
                args=(host, int(port), st.session_state.pkt_queue, st.session_state.stop_event),
                daemon=True,
            )
            t.start()
            st.session_state._udp_thread = t
            st.session_state.listening = True
            st.session_state.amp_history = []
            if st.session_state.har is not None:
                st.session_state.har.reset()
            st.rerun()
        if st.button("Stop", disabled=not st.session_state.listening):
            st.session_state.stop_event.set()
            st.session_state.listening = False
            st.rerun()

    mp = Path(model_path)
    if mp.is_file():
        if st.session_state.har is None or getattr(st.session_state, "_model_path", None) != str(mp):
            st.session_state.har = SmoothedHARClassifier(mp, smooth_alpha=smooth)
            st.session_state._model_path = str(mp)
        elif st.session_state.har is not None:
            st.session_state.har.smooth_alpha = smooth
    else:
        st.session_state.har = None
        st.warning(f"Model not found: `{model_path}`. Train with `python -m tebp.models.train`.")

    pq: queue.Queue = st.session_state.pkt_queue
    drained = 0
    while drained < 500:
        try:
            item = pq.get_nowait()
        except queue.Empty:
            break
        drained += 1
        if item[0] == "error":
            st.error(item[1])
            st.session_state.listening = False
            break
        if item[0] == "amp":
            amp = item[1]
            hist: list = st.session_state.amp_history
            hist.append(amp)
            if len(hist) > 4000:
                del hist[: len(hist) - 4000]
            if st.session_state.har is not None:
                st.session_state.har.push_amplitudes(amp)

    har: SmoothedHARClassifier | None = st.session_state.har
    label, conf, probs = "—", 0.0, np.array([])
    if har is not None:
        label, conf, probs = har.predict()

    with col_a:
        st.metric("Activity", label.upper() if label != "—" else "—")
        st.metric("Confidence", f"{conf:.0%}" if conf else "—")
        if probs.size and har is not None:
            st.bar_chart(
                {c: float(p) for c, p in zip(har.classes, probs)},
                height=200,
            )

    with col_b:
        hist = st.session_state.amp_history
        if len(hist) < 2:
            st.info("Waiting for CSI packets on UDP…")
        else:
            dfm = _metrics_from_amp_series(hist, max_frames=512)
            assert dfm is not None
            last = hist[-1]
            st.caption(
                f"Subcarriers: {last.shape[0]} · frames in buffer: {len(hist)} · "
                "“Adjacent MAD” = mean |Δamp| vs previous CSI snapshot (motion-sensitive)."
            )

            znorm = st.checkbox("Z-score each trace (easier to compare shapes)", value=True)
            plot_data: dict[str, np.ndarray] = {}
            for c, arr in dfm.items():
                s = np.asarray(arr, dtype=np.float64).copy()
                if znorm:
                    m, sd = float(np.mean(s)), float(np.std(s))
                    s = (s - m) / (sd + 1e-9) if sd > 1e-12 else s * 0.0
                plot_data[c] = s
            st.subheader("CSI traces (last frames)")
            st.line_chart(plot_data, height=260)

            c1, c2, c3, c4, c5 = st.columns(5)
            c1.metric("mean |amp|", f"{float(dfm['mean_amp'][-1]):.4f}")
            c2.metric("spatial σ", f"{float(dfm['spatial_std'][-1]):.4f}")
            c3.metric("adjacent MAD", f"{float(dfm['adjacent_mad'][-1]):.5f}")
            c4.metric("max−min", f"{float(dfm['min_max_range'][-1]):.4f}")
            c5.metric("p95−p5", f"{float(dfm['p95_p5_spread'][-1]):.4f}")

            st.subheader("Latest amplitude vs subcarrier")
            prof_n = min(256, last.shape[0])
            if last.shape[0] > prof_n:
                x = np.linspace(0, last.shape[0] - 1, prof_n)
                xp = np.arange(last.shape[0])
                prof = np.interp(x, xp, last.astype(np.float64))
            else:
                prof = last.astype(np.float64)
            st.bar_chart({"|CSI|": prof.tolist()}, height=220)

    if st.session_state.listening:
        import time

        time.sleep(0.15)
        st.rerun()


if __name__ == "__main__":
    main()
