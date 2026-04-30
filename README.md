# tebp — WiFi CSI activity recognition (Nexmon + ESP32 + Pi)

Recognize human activity (e.g. **waving** vs **not_waving**) in real time using Channel State Information (CSI) from a Raspberry Pi running [nexmon_csi](https://github.com/seemoo-lab/nexmon_csi), with an ESP32 (or any nearby AP) providing steady Wi-Fi traffic on a fixed channel.

## Architecture

1. **ESP32** — SoftAP on a fixed channel; provides Wi-Fi frames the Pi can sniff.
2. **Raspberry Pi** (BCM43455c0: 3B+, 4B, 5) — Nexmon CSI firmware; CSI exported as **UDP port 5500** on `wlan0`.
3. **Laptop** — This repo: ingest → parse → features → classifier → Streamlit dashboard.

Forward UDP 5500 from the Pi to the laptop (same LAN).

## 1. Raspberry Pi: Nexmon CSI receiver

### Build firmware (summary)

Full upstream instructions: [nexmon_csi README](https://github.com/seemoo-lab/nexmon_csi).

1. Clone [nexmon](https://github.com/seemoo-lab/nexmon) on the Pi.
2. Clone **this** `nexmon_csi` repo into `nexmon/patches/bcm43455c0/7_45_189/nexmon_csi`.
3. `source setup_env.sh` in nexmon root, then `make` (extract firmware assets).
4. `cd patches/bcm43455c0/7_45_189/nexmon_csi && make install-firmware`.
5. On newer Raspberry Pi OS / Pi 5, see [Makefile.rpi](https://github.com/seemoo-lab/nexmon_csi/blob/master/Makefile.rpi) and [discussion #395](https://github.com/seemoo-lab/nexmon_csi/discussions/395).

Build **nexutil** from `nexmon/utilities/nexutil`: `sudo make install USE_VENDOR_CMD=1`, then `sudo setcap cap_net_admin+ep /usr/bin/nexutil`.

### Runtime: enable CSI capture

Use the helper scripts in `scripts/` rather than running each step by hand:

- **`scripts/nexmon-csi-setup.sh`** — full one-time bring-up (NM unmanage, `make -f Makefile.rpi reload-full`, monitor + scan suppress, optional ESP32 SoftAP join + background ping).
- **`scripts/nexmon-csi-reapply.sh`** — re-applies `nexutil -s500` (CSI extractor) after reboot. Without this, UDP 5500 stays empty.

Both read `/etc/default/nexmon-csi-forward` for `NEXMON_CSI_CHANNEL`, `NEXMON_CSI_TX_MAC`, etc.

### Forward CSI UDP to your laptop

```bash
sudo cp scripts/csi_forward.py /usr/local/bin/
sudo cp scripts/systemd/nexmon-csi-forward.service /etc/systemd/system/
sudo cp scripts/systemd/nexmon-csi-reapply.service /etc/systemd/system/
sudo cp scripts/systemd/nexmon-csi-forward.default /etc/default/nexmon-csi-forward
# Edit /etc/default/nexmon-csi-forward (set CSI_FORWARD_DEST_IP to laptop).
sudo systemctl enable --now nexmon-csi-reapply nexmon-csi-forward
```

## 2. ESP32 transmitter

See [`firmware/esp32_tx/`](firmware/esp32_tx/) (`src/main.cpp`): minimal SoftAP. Match `NEXMON_CSI_CHANNEL` and `NEXMON_CSI_AP_BSSID` in `/etc/default/nexmon-csi-forward` to the AP you want CSI from.

## 3. Laptop: Python environment

```bash
uv sync
```

(or `pip install -e ".[dev]"` in a venv)

### Sanity-check the CSI stream

```bash
uv run python scripts/validate_csi_stream.py --seconds 5
```

Fails if no packets, all-zero IQ, or magic mismatch.

## 4. Record training data

### a) Manual (one class per session)

```bash
mkdir -p data/train/{waving,not_waving}
uv run python -m tebp.tools.record --duration 60 --output data/train/waving/session01.npz
uv run python -m tebp.tools.record --duration 60 --output data/train/not_waving/session01.npz
```

Each `.npz` contains `amplitudes` `(n_frames, n_subcarriers)` and `timestamps`. Class names are inferred from the subdirectory names.

### b) Camera-auto-labeled (standing / walking / waving)

Use the laptop camera + MediaPipe Pose to label each CSI frame in real time, so you can mix activities in a single session and let the camera split them.

```bash
uv sync --extra camera
uv run python -m tebp.tools.auto_record
```

A window opens showing the pose skeleton, the current label, and per-class CSI counts. Stand in front of the camera and switch between standing, walking, and waving; press `q` to stop. Each non-empty class is dumped to `data/train/<class>/auto_<timestamp>.npz` and is directly consumable by `tebp.models.train`.

Frames where no person is detected (or pose confidence is below `--min-conf`) are dropped instead of being mislabeled.

## 5. Train the classifier

```bash
uv run python -m tebp.models.train --data-dir data/train --output models/har.joblib
```

Tunable: `--window-size`, `--hop`, `--test-size`. Output is a joblib bundle (classifier + label encoder + window metadata) plus a `.json` sidecar.

## 6. Live dashboard

```bash
uv run streamlit run tebp/ui/streamlit_app.py
```

In the sidebar set the UDP host/port and the path to `models/har.joblib`. The UI shows the predicted activity, confidence, class probabilities, and live amplitude traces.

## Data format (nexmon_csi UDP)

Payload: magic `0x1111` (2 bytes), 1-byte rssi, 1-byte fc, 6-byte SrcMAC, 2-byte seqCnt, 2-byte core/NSS, 2-byte chanspec, 2-byte chip, then **interleaved int16** real/imag per subcarrier (BCM43455c0). Subcarrier count is inferred from payload length (64 / 128 / 256 for 20 / 40 / 80 MHz).

## License

Application code in this repository is provided for the course project. Nexmon / nexmon_csi remain under their respective upstream licenses; cite [nexmon](https://nexmon.org) and the WiNTECH 2019 CSI paper as required by the upstream project.
