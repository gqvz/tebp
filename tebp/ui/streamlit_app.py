"""Live HAR dashboard: UDP CSI → classifier → label + confidence + plot."""

from __future__ import annotations

import queue
import socket
import threading
from pathlib import Path

import numpy as np
import streamlit as st

from tebp.ingest.udp import UDPCSIReceiver
from tebp.models.inference import SmoothedHARClassifier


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
    st.caption("Standing / walking / waving — Nexmon CSI UDP (port 5500)")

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
            st.session_state.har._smooth_alpha = smooth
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
        if len(hist) >= 2:
            mat = np.stack(hist[-512:], axis=0)
            trace = np.mean(mat, axis=1)
            st.subheader("Mean amplitude (last frames)")
            st.line_chart(trace, height=320)
            st.caption(f"Subcarriers: {mat.shape[1]} · frames in buffer: {len(hist)}")
        else:
            st.info("Waiting for CSI packets on UDP…")

    if st.session_state.listening:
        import time

        time.sleep(0.15)
        st.rerun()


if __name__ == "__main__":
    main()
