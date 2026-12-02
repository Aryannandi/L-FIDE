"""Step 2: CPU-only calibration of L-FDIE fusion thresholds & weights.

Loads ``dataset_manifest.csv`` (from ``eval/prepare_dataset.py``), **strictly
filters to ``split in {"train", "val"}``** (the ``test`` split is never read,
never feature-extracted, never counted -- zero test leakage), extracts
L-FDIE forensic features on CPU, calibrates per-feature thresholds plus
lightweight logistic/linear fusion weights using **NumPy/stdlib only** to
**minimize FPR (<= ``max_fpr``, targeting ``fpr_target_low``..
``fpr_target_high`` = 0.05-0.10) while maximizing F1**, and writes
``eval/calibrated_config.json``.

Features (column names match the L-FDIE processors):

    ela_max_tile_z        analyze_ela(...).max_tile_z
    noise_outlier_count   analyze_noise_residual(...).outlier_tile_count
    copymove_clusters     analyze_copy_move(...).cluster_count
    dct_candidate_count   len(analyze_jpeg_compression(...).candidate_regions)  [JPEG only]

ELA/DCT run on CPU; noise + copy-move run on CPU (cv2). No GPU, no network,
no third-party ML (only NumPy + standard library).

Usage:

    python eval/calibrate.py [MANIFEST_CSV] [--output eval/calibrated_config.json]
        [--seed 42] [--max-fpr 0.10] [--ela-quality 90] [--data-root ...]
"""

from __future__ import annotations
# MODULE LOG: eval/calibrate.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import argparse
import csv
import json
import math
import sys
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "eval") not in sys.path:
    sys.path.insert(0, str(ROOT / "eval"))

from src.processors.ela import analyze_ela  # noqa: E402
from src.processors.image_forensics import analyze_copy_move, analyze_noise_residual  # noqa: E402
from src.processors.localization import analyze_jpeg_compression  # noqa: E402

try:
    from run_benchmark import _classification_metrics, _safe_div  # noqa: E402
except Exception:  # pragma: no cover - standalone fallback
    # TRACE: Internal helper: safe div — entry, exit, duration, and errors are logged.
    @log_call(LOG)
    def _safe_div(num: float, den: float) -> float:
        """Internal helper: safe div. Logs entry, exit, duration, and errors."""
        return float(num / den) if den > 0 else 0.0

    # TRACE: Internal helper: classification metrics — entry, exit, duration, and errors are logged.
    @log_call(LOG)
    def _classification_metrics(y_true, y_pred):  # type: ignore
        """Internal helper: classification metrics. Logs entry, exit, duration, and errors."""
        tp = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 1)
        fp = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 1)
        fn = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 0)
        tn = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 0)
        precision = _safe_div(tp, tp + fp)
        recall = _safe_div(tp, tp + fn)
        f1 = _safe_div(2 * precision * recall, precision + recall)
        return {
            "tp": tp, "fp": fp, "fn": fn, "tn": tn,
            "precision": round(precision, 4), "recall": round(recall, 4),
            "f1": round(f1, 4), "fpr": round(_safe_div(fp, fp + tn), 4),
            "fnr": round(_safe_div(fn, fn + tp), 4),
        }


# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

FEATURES = (
    "ela_max_tile_z",
    "noise_outlier_count",
    "copymove_clusters",
    "dct_candidate_count",
)

CALIBRATION_SPLITS = frozenset({"train", "val"})
EXCLUDED_SPLITS = frozenset({"test"})

LABEL_AUTHENTIC = "authentic"
LABEL_TAMPERED = "tampered"

JPEG_EXTENSIONS = {".jpg", ".jpeg"}

DEFAULT_MANIFEST = ROOT / "data" / "benchmark" / "dataset_manifest.csv"
DEFAULT_OUTPUT = ROOT / "eval" / "calibrated_config.json"
DEFAULT_SEED = 42
DEFAULT_ELA_QUALITY = 90
DEFAULT_MAX_FPR = 0.10
FPR_TARGET_LOW = 0.05
FPR_TARGET_HIGH = 0.10

CONFIG_VERSION = 1

# Deterministic CPU execution.
cv2.setNumThreads(1)


# ---------------------------------------------------------------------------
# Manifest loading + STRICT test-split exclusion
# ---------------------------------------------------------------------------

# TRACE: Internal helper: label to int — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _label_to_int(value) -> int:
    """Internal helper: label to int. Logs entry, exit, duration, and errors."""
    s = str(value).strip().lower()
    if s in {"1", "tampered", "forged", "manipulated", "fake", "positive"}:
        return 1
    if s in {"0", "authentic", "real", "clean", "negative"}:
        return 0
    # numeric fallback
    try:
        return int(float(s) != 0.0)
    except (TypeError, ValueError):
        return 0


# TRACE: Load calibration rows — entry, exit, duration, and errors are logged.
@log_call(LOG)
def load_calibration_rows(manifest_path: Path | str) -> list[dict[str, str]]:
    """Return ONLY rows with split in {train, val}. `test` never included.

    No filtering by anything else; `test`-split rows are dropped *before*
    any feature extraction or file access, so `test` files are never read.
    """

    manifest_path = Path(manifest_path)
    rows: list[dict[str, str]] = []
    with manifest_path.open(newline="", encoding="utf-8") as handle:
        for row in csv.DictReader(handle):
            split = str(row.get("split", "")).strip().lower()
            if split in EXCLUDED_SPLITS:
                continue
            if split not in CALIBRATION_SPLITS:
                continue  # strict allowlist; anything else excluded
            rows.append(row)
    return rows


# TRACE: Internal helper: resolve path — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _resolve_path(file_path: str, data_root: Path) -> Path:
    """Internal helper: resolve path. Logs entry, exit, duration, and errors."""
    p = Path(str(file_path))
    return p if p.is_absolute() else (data_root / p)


# ---------------------------------------------------------------------------
# L-FDIE feature extraction (CPU)
# ---------------------------------------------------------------------------

# TRACE: Extract features — entry, exit, duration, and errors are logged.
@log_call(LOG)
def extract_features(image_path: Path | str, *, ela_quality: int = DEFAULT_ELA_QUALITY) -> dict[str, float] | None:
    """Extract the 4 calibration features; None if image unreadable."""

    image_path = Path(image_path)
    features = {name: 0.0 for name in FEATURES}

    image_bgr = cv2.imread(str(image_path), cv2.IMREAD_COLOR)
    if image_bgr is None:
        return None

    # Noise residual outlier tiles (CPU).
    try:
        noise = analyze_noise_residual(image_bgr)
        features["noise_outlier_count"] = float(noise.get("outlier_tile_count", 0) or 0)
    except Exception:
        features["noise_outlier_count"] = 0.0

    # Copy-move clustered matches (CPU).
    try:
        cm = analyze_copy_move(image_bgr)
        features["copymove_clusters"] = float(cm.get("cluster_count", 0) or 0)
    except Exception:
        features["copymove_clusters"] = 0.0

    # ELA max-tile z-score (CPU); recompression-and-diff works on any image.
    try:
        ela = analyze_ela(str(image_path), quality=ela_quality)
        features["ela_max_tile_z"] = float(ela.get("max_tile_z", 0.0) or 0.0)
    except Exception:
        features["ela_max_tile_z"] = 0.0

    # DCT localization candidates (JPEG only, CPU).
    if image_path.suffix.lower() in JPEG_EXTENSIONS:
        try:
            dct = analyze_jpeg_compression(str(image_path))
            features["dct_candidate_count"] = float(len(dct.get("candidate_regions", []) or []))
        except Exception:
            features["dct_candidate_count"] = 0.0

    # sanitize: finite, non-negative
    for key, value in features.items():
        features[key] = float(value) if math.isfinite(value) and value > 0 else 0.0
    return features


# ---------------------------------------------------------------------------
# Calibration math (NumPy/stdlib only)
# ---------------------------------------------------------------------------

# TRACE: Internal helper: metrics — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _metrics(y_true, y_pred) -> dict:
    """Internal helper: metrics. Logs entry, exit, duration, and errors."""
    return _classification_metrics([int(v) for v in y_true], [int(v) for v in y_pred])


# TRACE: Select decision threshold — entry, exit, duration, and errors are logged.
@log_call(LOG)
def select_decision_threshold(
    y_true,
    scores,
    *,
    max_fpr: float = DEFAULT_MAX_FPR,
    fpr_target_low: float = FPR_TARGET_LOW,
    fpr_target_high: float = FPR_TARGET_HIGH,
) -> tuple[float, dict]:
    """Pick a score cutoff maximizing F1 s.t. FPR <= ``max_fpr``.

    Sweeps every candidate boundary between sorted unique scores (plus
    accept-all / reject-all sentinels). Among feasible cutoffs
    (``fpr <= max_fpr``) prefer max F1, then prefer FPR inside the target
    band [``fpr_target_low``, ``fpr_target_high``], then lower FPR, then
    higher precision, then higher recall. There is always a feasible
    solution (reject-all => FPR=0); F1=0 is allowed. Returns
    ``(threshold, metrics)``.
    """

    y = np.asarray([int(v) for v in y_true], dtype=int)
    s = np.asarray([float(v) for v in scores], dtype=float)
    if y.size == 0:
        return 1.0, _metrics([], [])

    uniq = sorted(set(s.tolist()))
    eps = 1e-9
    candidates = {1.0 + 1e9}  # reject-all sentinel
    candidates.add(float(uniq[0]) - eps)  # accept-all sentinel
    for v in uniq:
        candidates.add(float(v))
        candidates.add(float(v) + eps)
    # midpoints between consecutive unique scores
    for a, b in zip(uniq[:-1], uniq[1:]):
        candidates.add((a + b) / 2.0)

    feasible = []
    for t in sorted(candidates):
        pred = (s >= t).astype(int)
        m = _metrics(y.tolist(), pred.tolist())
        if m["fpr"] <= max_fpr + 1e-9:
            in_band = 1 if (fpr_target_low - 1e-9 <= m["fpr"] <= fpr_target_high + 1e-9) else 0
            key = (
                m["f1"],            # maximize F1
                in_band,            # target FPR band 0.05-0.10
                -m["fpr"],          # minimize FPR
                m["precision"],     # tie-break precision
                m["recall"],        # tie-break recall
                -t,                 # stable deterministic
            )
            feasible.append((key, t, m))

    if not feasible:  # pragma: no cover - reject-all is always feasible
        reject = _metrics(y.tolist(), [0] * y.size)
        return float(uniq[-1] + eps), reject

    feasible.sort(key=lambda item: item[0], reverse=True)
    best_key, best_t, best_m = feasible[0]
    return float(best_t), best_m


# TRACE: Internal helper: calibrate feature threshold — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _calibrate_feature_threshold(y_true, scores, *, max_fpr: float = DEFAULT_MAX_FPR) -> float:
    """Per-feature threshold maximizing F1 s.t. FPR <= max_fpr (single feature)."""

    t, _ = select_decision_threshold(y_true, scores, max_fpr=max_fpr)
    return float(t)


# TRACE: Internal helper: fit logistic regression — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _fit_logistic_regression(
    X: np.ndarray,
    y: np.ndarray,
    *,
    l2: float = 1e-3,
    lr: float = 0.5,
    n_iter: int = 600,
) -> tuple[np.ndarray, float]:
    """Lightweight binary logistic regression (NumPy only, deterministic).

    Minimizes mean binary cross-entropy + L2 on (standardized) features.
    No randomness (zero init, full-batch gradient descent).
    """

    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    n, d = X.shape
    w = np.zeros(d, dtype=float)
    b = 0.0
    if n == 0:
        return w, b
    for _ in range(int(n_iter)):
        z = X @ w + b
        p = 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))
        error = p - y
        grad_w = (X.T @ error) / n + l2 * w
        grad_b = float(np.mean(error))
        w -= lr * grad_w
        b -= lr * grad_b
    return w, b


# TRACE: Internal helper: fit linear fusion — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _fit_linear_fusion(X: np.ndarray, y: np.ndarray, *, ridge: float = 1e-3) -> tuple[np.ndarray, float]:
    """Lightweight ridge-regression linear fusion on {0,1} labels (NumPy only)."""

    X = np.asarray(X, dtype=float)
    y = np.asarray(y, dtype=float)
    n, d = X.shape
    Xa = np.column_stack([X, np.ones(n)])
    reg = ridge * np.eye(d + 1)
    reg[-1, -1] = 0.0  # don't penalize bias
    try:
        beta = np.linalg.solve(Xa.T @ Xa + reg, Xa.T @ y)
    except np.linalg.LinAlgError:
        beta = np.linalg.lstsq(Xa.T @ Xa + reg, Xa.T @ y, rcond=None)[0]
    return beta[:d], float(beta[d])


# TRACE: Internal helper: sigmoid — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _sigmoid(z):
    """Internal helper: sigmoid. Logs entry, exit, duration, and errors."""
    return 1.0 / (1.0 + np.exp(-np.clip(z, -30.0, 30.0)))


# ---------------------------------------------------------------------------
# Main calibration
# ---------------------------------------------------------------------------

# TRACE: Calibrate — entry, exit, duration, and errors are logged.
@log_call(LOG)
def calibrate(
    manifest_path: Path | str = DEFAULT_MANIFEST,
    *,
    output: Path | str = DEFAULT_OUTPUT,
    seed: int = DEFAULT_SEED,
    max_fpr: float = DEFAULT_MAX_FPR,
    fpr_target_low: float = FPR_TARGET_LOW,
    fpr_target_high: float = FPR_TARGET_HIGH,
    ela_quality: int = DEFAULT_ELA_QUALITY,
    data_root: Path | str | None = None,
    method: str = "logistic",  # "logistic" or "linear"
    write: bool = True,
) -> dict:
    """Calibrate thresholds + fusion weights on train+val ONLY; write config."""

    manifest_path = Path(manifest_path).resolve()
    data_root = Path(data_root).resolve() if data_root else manifest_path.parent

    # ---- STRICT split filtering BEFORE any file access / feature extraction.
    rows = load_calibration_rows(manifest_path)
    # `test` split is never read; assert nothing slipped through.
    assert all(str(r.get("split", "")).strip().lower() in CALIBRATION_SPLITS for r in rows)
    assert not any(str(r.get("split", "")).strip().lower() in EXCLUDED_SPLITS for r in rows)

    n_train = sum(1 for r in rows if r["split"].strip().lower() == "train")
    n_val = sum(1 for r in rows if r["split"].strip().lower() == "val")

    # ---- feature extraction (CPU); preserve order; drop unreadable.
    feature_rows: list[dict[str, float]] = []
    labels: list[int] = []
    splits: list[str] = []
    n_skipped_unreadable = 0

    for row in rows:
        image_path = _resolve_path(row.get("file_path", ""), data_root)
        feats = extract_features(image_path, ela_quality=ela_quality)
        if feats is None:
            n_skipped_unreadable += 1
            continue
        feature_rows.append(feats)
        labels.append(_label_to_int(row.get("label")))
        splits.append(row["split"].strip().lower())

    if not feature_rows:
        raise RuntimeError(
            "No usable train/val samples (split in {'train','val'}) with readable images "
            f"in {manifest_path}; cannot calibrate."
        )

    X = np.array([[f[name] for name in FEATURES] for f in feature_rows], dtype=float)
    y = np.array(labels, dtype=int)

    # ---- per-feature calibrated thresholds (FPR <= max_fpr, max F1).
    feature_thresholds = {}
    for j, name in enumerate(FEATURES):
        feature_thresholds[name] = _calibrate_feature_threshold(y, X[:, j], max_fpr=max_fpr)

    # ---- standardization for lightweight fusion.
    mean = X.mean(axis=0)
    scale = X.std(axis=0)
    scale = np.where(scale > 1e-12, scale, 1.0)
    Z = (X - mean) / scale

    # ---- lightweight fusion weights (NumPy only).
    if method == "linear":
        weights, bias = _fit_linear_fusion(Z, y)
        scores = Z @ weights + bias
        method_name = "linear_fusion"
    else:
        weights, bias = _fit_logistic_regression(Z, y)
        scores = _sigmoid(Z @ weights + bias)
        method_name = "logistic_fusion"

    # ---- calibrate fusion decision threshold: FPR <= max_fpr, maximize F1.
    decision_threshold, cal_metrics = select_decision_threshold(
        y.tolist(), scores.tolist(),
        max_fpr=max_fpr, fpr_target_low=fpr_target_low, fpr_target_high=fpr_target_high,
    )

    # final predictions at chosen threshold (on train+val, for reporting only).
    pred = (np.asarray(scores) >= decision_threshold).astype(int)
    final_metrics = _metrics(y.tolist(), pred.tolist())

    n_positive = int(np.sum(y == 1))
    n_negative = int(np.sum(y == 0))

    config = {
        "version": CONFIG_VERSION,
        "method": method_name,
        "fusion": "score >= decision_threshold => tampered(1); uses standardized features",
        "seed": int(seed),
        "deterministic": True,
        "device": "cpu",
        "features": list(FEATURES),
        # strict split discipline
        "splits_used": sorted(CALIBRATION_SPLITS),
        "excluded_splits": sorted(EXCLUDED_SPLITS),
        "test_split_touched": False,
        "n_train": int(n_train),
        "n_val": int(n_val),
        "n_samples": int(len(feature_rows)),
        "n_positive": n_positive,
        "n_negative": n_negative,
        "n_skipped_unreadable": int(n_skipped_unreadable),
        "label_mapping": {"authentic": 0, "tampered": 1},
        # calibrated per-feature thresholds
        "feature_thresholds": {k: round(float(v), 6) for k, v in feature_thresholds.items()},
        # standardization
        "normalization": {
            "mean": [round(float(v), 6) for v in mean.tolist()],
            "scale": [round(float(v), 6) for v in scale.tolist()],
        },
        # lightweight fusion weights
        "weights": [round(float(v), 6) for v in weights.tolist()],
        "bias": round(float(bias), 6),
        "decision_threshold": round(float(decision_threshold), 6),
        # FPR objective
        "max_fpr": float(max_fpr),
        "fpr_target_low": float(fpr_target_low),
        "fpr_target_high": float(fpr_target_high),
        "target_fpr": float(fpr_target_high),
        # measured calibration metrics on train+val (NOT test)
        "calibration_metrics": {k: round(float(v), 4) if isinstance(v, float) else v
                                for k, v in final_metrics.items()},
        "calibration_metrics_at_selected_threshold": cal_metrics,
        # provenance
        "ela_quality": int(ela_quality),
        "manifest_path": str(manifest_path),
        "data_root": str(data_root),
    }

    if write:
        out_path = Path(output).resolve()
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(config, indent=2), encoding="utf-8")

    return config


# TRACE: Main — entry, exit, duration, and errors are logged.
@log_call(LOG)
def main(argv: list[str] | None = None) -> int:
    """Main. Logs entry, exit, duration, and errors."""
    parser = argparse.ArgumentParser(description="Calibrate L-FDIE fusion (Step 2; train+val only, CPU).")
    parser.add_argument("manifest", type=Path, nargs="?", default=DEFAULT_MANIFEST)
    parser.add_argument("--output", type=Path, default=DEFAULT_OUTPUT)
    parser.add_argument("--data-root", type=Path, default=None)
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--max-fpr", type=float, default=DEFAULT_MAX_FPR)
    parser.add_argument("--fpr-target-low", type=float, default=FPR_TARGET_LOW)
    parser.add_argument("--fpr-target-high", type=float, default=FPR_TARGET_HIGH)
    parser.add_argument("--ela-quality", type=int, default=DEFAULT_ELA_QUALITY)
    parser.add_argument("--method", choices=["logistic", "linear"], default="logistic")
    args = parser.parse_args(argv)

    config = calibrate(
        args.manifest,
        output=args.output,
        seed=args.seed,
        max_fpr=args.max_fpr,
        fpr_target_low=args.fpr_target_low,
        fpr_target_high=args.fpr_target_high,
        ela_quality=args.ela_quality,
        data_root=args.data_root,
        method=args.method,
    )

    print(f"Wrote {Path(args.output).resolve()}")
    print(f"method={config['method']} n_samples={config['n_samples']} "
          f"n_train={config['n_train']} n_val={config['n_val']} "
          f"n_pos={config['n_positive']} n_neg={config['n_negative']}")
    m = config["calibration_metrics"]
    print(f"calibration(train+val): F1={m['f1']} FPR={m['fpr']} "
          f"precision={m['precision']} recall={m['recall']} "
          f"decision_threshold={config['decision_threshold']} max_fpr={config['max_fpr']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
