# tebp

```bash
uv sync

sudo cp scripts/csi_forward.py /usr/local/bin/
sudo cp scripts/systemd/nexmon-csi-forward.service /etc/systemd/system/
sudo cp scripts/systemd/nexmon-csi-reapply.service /etc/systemd/system/
sudo cp scripts/systemd/nexmon-csi-forward.default /etc/default/nexmon-csi-forward
sudo systemctl enable --now nexmon-csi-reapply nexmon-csi-forward

mkdir -p data/train/{waving,not_waving}
uv run python -m tebp.tools.record --duration 60 --output data/train/waving/session01.npz
uv run python -m tebp.tools.record --duration 60 --output data/train/not_waving/session01.npz

uv run python -m tebp.models.train --data-dir data/train --output models/har.joblib

uv run streamlit run tebp/ui/streamlit_app.py
```
