# tebp — WiFi CSI activity recognition (Nexmon + ESP32 + Pi)

Recognize **standing**, **walking**, and **waving** in real time using Channel State Information (CSI) from a Raspberry Pi running [nexmon_csi](https://github.com/seemoo-lab/nexmon_csi), with an ESP32 providing steady Wi-Fi traffic on a fixed channel.

## Architecture

1. **ESP32** — SoftAP or STA on a fixed channel; sends periodic traffic so the Pi receives frames.
2. **Raspberry Pi** (BCM43455c0: 3B+, 4B, 5) — Nexmon CSI firmware; CSI exported as **UDP port 5500** on `wlan0`.
3. **Laptop** — This repo: ingest → parse → features → classifier → Streamlit dashboard.

Forward UDP 5500 from the Pi to the laptop (same LAN, `socat`, or SSH tunnel).

## 1. Raspberry Pi: Nexmon CSI receiver

### Build firmware (summary)

Full upstream instructions: [nexmon_csi README](https://github.com/seemoo-lab/nexmon_csi).

1. Clone [nexmon](https://github.com/seemoo-lab/nexmon) on the Pi.
2. Clone **this** `nexmon_csi` repo into `nexmon/patches/bcm43455c0/7_45_189/nexmon_csi`.
3. `source setup_env.sh` in nexmon root, then `make` (extract firmware assets).
4. `cd patches/bcm43455c0/7_45_189/nexmon_csi && make install-firmware`.
5. On newer Raspberry Pi OS / Pi 5, see [Makefile.rpi](https://github.com/seemoo-lab/nexmon_csi/blob/master/Makefile.rpi) and [discussion #395](https://github.com/seemoo-lab/nexmon_csi/discussions/395).

Build **nexutil** from `nexmon/utilities/nexutil` (`make && sudo make install`).

### Runtime: enable CSI capture

Replace `wlan0` if your interface differs. Run as root where needed.

```bash
sudo pkill wpa_supplicant || true
sudo ifconfig wlan0 up
```

Generate parameters (example: channel **36**, **20 MHz**, core 1, stream 1, filter by ESP32 MAC and data frame subtype `0x08`):

```bash
cd /path/to/nexmon_csi/utils/makecsiparams
make   # if not built
./makecsiparams -c 36/20 -C 1 -N 1 -m aa:bb:cc:dd:ee:ff -b 0x08
```

Copy the printed base64 string, then:

```bash
sudo nexutil -Iwlan0 -s500 -b -l34 -v'<PASTE_BASE64_HERE>'
```

Add monitor interface (required for bcm43455c0):

```bash
sudo iw phy "$(iw dev wlan0 info | gawk '/wiphy/ {print "phy"$2}')" interface add mon0 type monitor
sudo ifconfig mon0 up
```

**Important:** Capture CSI UDP on **`wlan0`**, not `mon0` ([nexmon_csi FAQ](https://github.com/seemoo-lab/nexmon_csi)).

Verify channel:

```bash
nexutil -Iwlan0 -k
```

### Forward CSI UDP to your laptop

On the Pi (laptop IP `192.168.1.100`):

```bash
sudo socat UDP4-RECVFROM:5500,fork UDP4-DATAGRAM:192.168.1.100:5500
```

Or run the Python ingest on the Pi and tunnel. For development, run Streamlit on the same machine as the UDP listener and point it at `0.0.0.0:5500`.

## 2. ESP32 transmitter

See [`firmware/esp32_tx/`](firmware/esp32_tx/). Flash the sketch, set `WIFI_SSID` / `WIFI_PASSWORD` (or use SoftAP-only mode constants in the sketch). Note the ESP32 **Wi‑Fi MAC** for `makecsiparams -m`.

## 3. Laptop: Python environment

```bash
cd /home/gqvz/dev/tebp
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

## 4. Record training data

Create class folders under `data/train/`:

```bash
mkdir -p data/train/{standing,walking,waving}
python -m tebp.tools.record --host 0.0.0.0 --port 5500 --duration 120 --output data/train/standing/session01.npz
# repeat for walking, waving with different filenames
```

Each `.npz` contains `amplitudes` `(n_frames, n_subcarriers)` and `timestamps`.

## 5. Train the classifier

```bash
python -m tebp.models.train --data-dir data/train --output models/har.joblib
```

**Demo without hardware:** generate synthetic `.npz` files and a small model:

```bash
python -m tebp.models.bootstrap_demo --data-dir data/train --output models/har.joblib
```

## 6. Live dashboard

```bash
streamlit run tebp/ui/streamlit_app.py
```

In the sidebar, set **UDP bind host/port**, path to **`models/har.joblib`**, and optional class names. The UI shows the predicted activity, confidence, and a scrolling mean-amplitude plot.

## Data format (nexmon_csi UDP, post–PR #256)

Payload: magic `0x1111` (2 bytes), 6-byte MAC, 2-byte frame sequence, 2-byte core/stream, 2-byte chanspec, 2-byte chip ID, then **interleaved int16** real/imag per subcarrier (BCM43455c0). Subcarrier count is inferred from payload length (64 / 128 / 256 for 20 / 40 / 80 MHz).

## License

Application code in this repository is provided for the course project. Nexmon / nexmon_csi remain under their respective upstream licenses; cite [nexmon](https://nexmon.org) and the WiNTECH 2019 CSI paper as required by the upstream project.
