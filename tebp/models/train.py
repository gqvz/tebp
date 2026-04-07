"""Train RandomForest on recorded CSI amplitude windows."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import List, Tuple

import joblib
import numpy as np
from sklearn.ensemble import RandomForestClassifier
from sklearn.metrics import classification_report, confusion_matrix
from sklearn.model_selection import train_test_split
from sklearn.preprocessing import LabelEncoder

from tebp.features.extract import compute_features


def _load_labeled_windows(
    data_dir: Path,
    window_size: int,
    hop: int,
) -> Tuple[np.ndarray, np.ndarray, List[str]]:
    X_list: list[np.ndarray] = []
    y_list: list[str] = []

    classes = sorted(
        d.name
        for d in data_dir.iterdir()
        if d.is_dir()
        and not d.name.startswith(".")
        and any(d.glob("*.npz"))
    )
    if not classes:
        raise SystemExit(
            f"No class subdirectories with .npz files under {data_dir}"
        )

    min_sub: int | None = None
    for label in classes:
        class_dir = data_dir / label
        for npz_path in sorted(class_dir.glob("*.npz")):
            data = np.load(npz_path)
            if "amplitudes" not in data:
                continue
            amp = np.asarray(data["amplitudes"], dtype=np.float64)
            if amp.ndim != 2 or amp.shape[0] < window_size:
                continue
            n_sub = amp.shape[1]
            min_sub = n_sub if min_sub is None else min(min_sub, n_sub)

    if min_sub is None:
        raise SystemExit("No valid .npz files with amplitudes found")

    for label in classes:
        class_dir = data_dir / label
        for npz_path in sorted(class_dir.glob("*.npz")):
            data = np.load(npz_path)
            if "amplitudes" not in data:
                continue
            amp = np.asarray(data["amplitudes"], dtype=np.float64)[:, :min_sub]
            if amp.shape[0] < window_size:
                continue
            for start in range(0, amp.shape[0] - window_size + 1, hop):
                w = amp[start : start + window_size]
                X_list.append(compute_features(w))
                y_list.append(label)

    if not X_list:
        raise SystemExit("No training windows extracted; check window_size and data")

    X = np.stack(X_list, axis=0)
    y = np.array(y_list)
    return X, y, classes


def train_and_save(
    data_dir: Path,
    output_path: Path,
    window_size: int = 32,
    hop: int = 8,
    test_size: float = 0.2,
    seed: int = 42,
) -> None:
    X, y_str, class_names = _load_labeled_windows(data_dir, window_size, hop)
    le = LabelEncoder()
    le.fit(class_names)
    y = le.transform(y_str)

    X_train, X_test, y_train, y_test = train_test_split(
        X, y, test_size=test_size, random_state=seed, stratify=y
    )

    clf = RandomForestClassifier(
        n_estimators=200,
        max_depth=12,
        min_samples_leaf=2,
        random_state=seed,
        class_weight="balanced_subsample",
    )
    clf.fit(X_train, y_train)

    y_pred = clf.predict(X_test)
    print(classification_report(y_test, y_pred, target_names=le.classes_))
    print("confusion_matrix:\n", confusion_matrix(y_test, y_pred))

    output_path.parent.mkdir(parents=True, exist_ok=True)
    bundle = {
        "classifier": clf,
        "label_encoder": le,
        "window_size": window_size,
        "hop": hop,
        "n_subcarriers": None,  # filled from first recording at inference if needed
        "class_names": list(le.classes_),
    }
    joblib.dump(bundle, output_path)
    meta_path = output_path.with_suffix(".json")
    meta_path.write_text(
        json.dumps(
            {
                "window_size": window_size,
                "hop": hop,
                "classes": list(le.classes_),
            },
            indent=2,
        ),
        encoding="utf-8",
    )
    print(f"Saved model to {output_path}")


def main() -> None:
    p = argparse.ArgumentParser(description="Train HAR model from tebp-record .npz files")
    p.add_argument(
        "--data-dir",
        type=Path,
        default=Path("data/train"),
        help="Directory with subdirs per class (standing, walking, ...)",
    )
    p.add_argument(
        "--output",
        type=Path,
        default=Path("models/har.joblib"),
        help="Output joblib path",
    )
    p.add_argument("--window-size", type=int, default=32)
    p.add_argument("--hop", type=int, default=8)
    p.add_argument("--test-size", type=float, default=0.2)
    p.add_argument("--seed", type=int, default=42)
    args = p.parse_args()
    train_and_save(
        args.data_dir,
        args.output,
        window_size=args.window_size,
        hop=args.hop,
        test_size=args.test_size,
        seed=args.seed,
    )


if __name__ == "__main__":
    main()
