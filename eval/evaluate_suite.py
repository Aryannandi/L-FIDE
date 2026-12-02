"""Held-out test evaluation, ablation, robustness, and resource benchmarking for L-FDIE."""

from __future__ import annotations
# MODULE LOG: eval/evaluate_suite.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)


import argparse
import csv
import json
import logging
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image, ImageFilter

from eval.calibrate import extract_features
from eval.run_benchmark import _classification_metrics, _localization_metrics
from src.logging_config import configure_logging
from src.processors.ela import analyze_ela
from src.processors.image_forensics import analyze_copy_move

logger = logging.getLogger(__name__)

FEATURE_NAMES = (
    "ela_max_tile_z",
    "noise_outlier_count",
    "copymove_clusters",
    "dct_candidate_count",
)

DEFAULT_MANIFEST = Path("data/benchmark/dataset_manifest.csv")
DEFAULT_CONFIG = Path("eval/calibrated_config.json")
DEFAULT_JSON_OUT = Path("eval/calibration_results.json")
DEFAULT_MD_OUT = Path("eval/calibration_report.md")


# TRACE: Internal helper: roc auc — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _roc_auc(y_true: list[int], y_score: list[float]) -> float:
    """Compute ROC-AUC via trapezoidal rule in pure NumPy."""
    yt = np.asarray(y_true, dtype=np.int32)
    ys = np.asarray(y_score, dtype=np.float64)
    pos = int((yt == 1).sum())
    neg = int((yt == 0).sum())
    if pos == 0 or neg == 0:
        return 0.0
    order = np.argsort(-ys, kind="mergesort")
    yt_sorted = yt[order]
    tps = np.cumsum(yt_sorted == 1)
    fps = np.cumsum(yt_sorted == 0)
    tpr = np.concatenate(([0.0], tps / pos))
    fpr = np.concatenate(([0.0], fps / neg))
    return float(np.trapz(tpr, fpr))


# TRACE: Internal helper: pr auc — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _pr_auc(y_true: list[int], y_score: list[float]) -> float:
    """Compute Precision-Recall AUC in pure NumPy."""
    yt = np.asarray(y_true, dtype=np.int32)
    ys = np.asarray(y_score, dtype=np.float64)
    pos = int((yt == 1).sum())
    if pos == 0:
        return 0.0
    order = np.argsort(-ys, kind="mergesort")
    yt_sorted = yt[order]
    tps = np.cumsum(yt_sorted == 1)
    fps = np.cumsum(yt_sorted == 0)
    precision = tps / np.maximum(tps + fps, 1)
    recall = tps / pos
    precision = np.concatenate(([1.0], precision))
    recall = np.concatenate(([0.0], recall))
    return float(np.trapz(precision, recall))


# TRACE: Score fusion — entry, exit, duration, and errors are logged.
@log_call(LOG)
def score_fusion(features: dict[str, float], config: dict[str, Any]) -> float:
    """Compute calibrated fusion score from extracted features."""
    norm = config["normalization"]
    weights = config["weights"]
    bias = float(config["bias"])
    z = bias
    for idx, name in enumerate(FEATURE_NAMES):
        mean = float(norm["mean"][idx])
        scale = float(norm["scale"][idx]) or 1.0
        val = (float(features.get(name, 0.0)) - mean) / scale
        z += float(weights[idx]) * val
    if config.get("method") == "logistic":
        z = max(-30.0, min(30.0, z))
        return float(1.0 / (1.0 + np.exp(-z)))
    return float(z)


# TRACE: Load test rows — entry, exit, duration, and errors are logged.
@log_call(LOG)
def load_test_rows(manifest_path: Path) -> list[dict[str, str]]:
    """Load strictly split == 'test' rows from dataset_manifest.csv."""
    with manifest_path.open("r", encoding="utf-8", newline="") as handle:
        reader = csv.DictReader(handle)
        return [
            row
            for row in reader
            if (row.get("split") or "").strip().lower() == "test"
        ]


# TRACE: Internal helper: eval samples — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _eval_samples(
    rows: list[dict[str, str]],
    data_root: Path,
    config: dict[str, Any],
    transform_fn: Any = None,
) -> dict[str, Any]:
    """Evaluate a list of manifest rows with optional image transform."""
    ela_quality = int(config.get("ela_quality", 90))
    threshold = float(config.get("decision_threshold", 0.5))
    y_true: list[int] = []
    y_pred: list[int] = []
    y_score: list[float] = []
    per_feature_scores: dict[str, list[float]] = {f: [] for f in FEATURE_NAMES}
    loc_metrics: list[dict[str, float]] = []
    times: list[float] = []

    tracemalloc.start()
    with tempfile.TemporaryDirectory() as tmpdir:
        tmp_path = Path(tmpdir)
        for idx, row in enumerate(rows):
            src_path = (data_root / row["file_path"]).resolve()
            if not src_path.exists():
                continue
            eval_path = src_path
            if transform_fn is not None:
                eval_path = transform_fn(src_path, tmp_path / f"t_{idx}.jpg")
            label = 1 if (row.get("label") or "").strip().lower() == "tampered" else 0
            t0 = time.perf_counter()
            feats = extract_features(eval_path, ela_quality=ela_quality)
            if feats is None:
                continue
            score = score_fusion(feats, config)
            elapsed = time.perf_counter() - t0
            times.append(elapsed)
            y_true.append(label)
            y_score.append(score)
            y_pred.append(1 if score >= threshold else 0)
            for fname in FEATURE_NAMES:
                per_feature_scores[fname].append(float(feats[fname]))

            mask_rel = (row.get("mask_path") or "").strip()
            if label == 1 and mask_rel and transform_fn is None:
                mask_path = (data_root / mask_rel).resolve()
                if mask_path.exists():
                    gt = np.asarray(Image.open(mask_path).convert("L")) > 127
                    ela_res = analyze_ela(eval_path, quality=ela_quality)
                    # Localization IoU/Dice use ELA regions AND copy-move candidate_regions.
                    regions = list(ela_res.get("ela_candidate_regions", []) or [])
                    img = cv2.imread(str(eval_path), cv2.IMREAD_COLOR)
                    if img is not None:
                        copy_move_res = analyze_copy_move(img)
                        regions.extend(copy_move_res.get("candidate_regions", []) or [])
                    loc_metrics.append(_localization_metrics(gt, regions))

    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    cls = _classification_metrics(y_true, y_pred)
    tn = cls["tn"]
    fp = cls["fp"]
    fn = cls["fn"]
    tp = cls["tp"]
    fpr = fp / (fp + tn) if (fp + tn) > 0 else 0.0
    fnr = fn / (fn + tp) if (fn + tp) > 0 else 0.0
    cls["fpr"] = fpr
    cls["fnr"] = fnr
    cls["roc_auc"] = _roc_auc(y_true, y_score)
    cls["pr_auc"] = _pr_auc(y_true, y_score)

    loc_summary = {}
    if loc_metrics:
        for key in ("iou", "dice", "pixel_precision", "pixel_recall"):
            loc_summary[key] = float(np.mean([m[key] for m in loc_metrics]))

    ablation: dict[str, dict[str, float]] = {}
    f_thresholds = config.get("feature_thresholds", {})
    for fname in FEATURE_NAMES:
        f_scores = per_feature_scores[fname]
        f_thr = float(f_thresholds.get(fname, 0.0))
        f_pred = [1 if s >= f_thr else 0 for s in f_scores]
        f_cls = _classification_metrics(y_true, f_pred)
        f_fp, f_tn = f_cls["fp"], f_cls["tn"]
        f_cls["fpr"] = f_fp / (f_fp + f_tn) if (f_fp + f_tn) > 0 else 0.0
        f_cls["roc_auc"] = _roc_auc(y_true, f_scores)
        ablation[fname] = f_cls

    return {
        "n_samples": len(y_true),
        "classification": cls,
        "localization": loc_summary,
        "ablation": ablation,
        "resources": {
            "mean_cpu_seconds_per_image": float(np.mean(times)) if times else 0.0,
            "peak_ram_mb": float(peak_bytes / (1024 * 1024)),
        },
    }


# TRACE: Internal helper: make jpeg transform — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _make_jpeg_transform(quality: int):
    """Internal helper: make jpeg transform. Logs entry, exit, duration, and errors."""
    # TRACE: Internal helper: fn — entry, exit, duration, and errors are logged.
    @log_call(LOG)
    def _fn(src: Path, dst: Path) -> Path:
        """Internal helper: fn. Logs entry, exit, duration, and errors."""
        with Image.open(src) as img:
            img.convert("RGB").save(dst, format="JPEG", quality=quality)
        return dst
    return _fn


# TRACE: Internal helper: make resize transform — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _make_resize_transform(scale: float):
    """Internal helper: make resize transform. Logs entry, exit, duration, and errors."""
    # TRACE: Internal helper: fn — entry, exit, duration, and errors are logged.
    @log_call(LOG)
    def _fn(src: Path, dst: Path) -> Path:
        """Internal helper: fn. Logs entry, exit, duration, and errors."""
        with Image.open(src) as img:
            w, h = img.size
            nw, nh = max(32, int(w * scale)), max(32, int(h * scale))
            img.convert("RGB").resize((nw, nh), Image.Resampling.BILINEAR).save(dst, format="JPEG", quality=92)
        return dst
    return _fn


# TRACE: Internal helper: make blur transform — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _make_blur_transform(radius: float):
    """Internal helper: make blur transform. Logs entry, exit, duration, and errors."""
    # TRACE: Internal helper: fn — entry, exit, duration, and errors are logged.
    @log_call(LOG)
    def _fn(src: Path, dst: Path) -> Path:
        """Internal helper: fn. Logs entry, exit, duration, and errors."""
        with Image.open(src) as img:
            img.convert("RGB").filter(ImageFilter.GaussianBlur(radius=radius)).save(dst, format="JPEG", quality=92)
        return dst
    return _fn


# TRACE: Render calibration report — entry, exit, duration, and errors are logged.
@log_call(LOG)
def render_calibration_report(results: dict[str, Any]) -> str:
    """Render Step 4 markdown report from evaluation results."""
    cls = results["test"]["classification"]
    loc = results["test"].get("localization", {})
    res = results["test"]["resources"]
    lines = [
        "# L-FDIE Calibration & Held-Out Evaluation Report",
        "",
        f"- **Dataset / Mode**: `{results.get('mode', 'external')}`",
        f"- **Held-out Test Samples**: `{results['test']['n_samples']}`",
        f"- **Peak RAM (`tracemalloc`)**: `{res['peak_ram_mb']:.2f} MB`",
        f"- **Mean CPU Time / Image**: `{res['mean_cpu_seconds_per_image']:.4f} s`",
        "",
        "## 1. Held-Out Test Detection Metrics",
        "",
        "| Metric | Value |",
        "| :--- | ---: |",
        f"| Precision | {cls['precision']:.4f} |",
        f"| Recall | {cls['recall']:.4f} |",
        f"| F1 | {cls['f1']:.4f} |",
        f"| FPR | {cls['fpr']:.4f} |",
        f"| FNR | {cls['fnr']:.4f} |",
        f"| ROC-AUC | {cls['roc_auc']:.4f} |",
        f"| PR-AUC | {cls['pr_auc']:.4f} |",
        "",
    ]
    if loc:
        lines.extend([
            "## 2. Localization Metrics (Ground-Truth Masks)",
            "",
            "| Metric | Mean |",
            "| :--- | ---: |",
            f"| IoU | {loc.get('iou', 0.0):.4f} |",
            f"| Dice | {loc.get('dice', 0.0):.4f} |",
            f"| Pixel Precision | {loc.get('pixel_precision', 0.0):.4f} |",
            f"| Pixel Recall | {loc.get('pixel_recall', 0.0):.4f} |",
            "",
        ])
    lines.extend([
        "## 3. Ablation Study (Individual Signals vs. Fusion)",
        "",
        "| Signal | F1 | FPR | ROC-AUC |",
        "| :--- | ---: | ---: | ---: |",
        f"| **Calibrated Fusion** | **{cls['f1']:.4f}** | **{cls['fpr']:.4f}** | **{cls['roc_auc']:.4f}** |",
    ])
    for fname, metrics in results["test"]["ablation"].items():
        lines.append(
            f"| `{fname}` | {metrics['f1']:.4f} | {metrics['fpr']:.4f} | {metrics['roc_auc']:.4f} |"
        )
    lines.extend([
        "",
        "## 4. Robustness Testing",
        "",
        "| Perturbation | F1 | FPR | ROC-AUC |",
        "| :--- | ---: | ---: | ---: |",
    ])
    for name, rob in results.get("robustness", {}).items():
        rc = rob["classification"]
        lines.append(f"| {name} | {rc['f1']:.4f} | {rc['fpr']:.4f} | {rc['roc_auc']:.4f} |")
    lines.extend([
        "",
        "## 5. Documented Limitations",
        "- L-FDIE is a lightweight CPU-first forensic examination aid (`assessment: NOT_DETERMINED`), not a binary authenticity proof.",
        "- Heavy JPEG recompression (`Q<=50`) and Gaussian blur attenuate high-frequency ELA and noise-residual cues.",
        "- Copy-move detection relies on ORB keypoints and may miss smooth/low-texture cloned regions.",
        "",
    ])
    return "\n".join(lines)


# TRACE: Run evaluation — entry, exit, duration, and errors are logged.
@log_call(LOG)
def run_evaluation(
    manifest_path: Path = DEFAULT_MANIFEST,
    config_path: Path = DEFAULT_CONFIG,
    data_root: Path | None = None,
    json_out: Path = DEFAULT_JSON_OUT,
    md_out: Path = DEFAULT_MD_OUT,
) -> dict[str, Any]:
    """Run held-out test evaluation, ablation, robustness, and resource benchmark."""
    root = data_root or manifest_path.parent
    config = json.loads(config_path.read_text(encoding="utf-8"))
    test_rows = load_test_rows(manifest_path)
    if not test_rows:
        raise ValueError(f"No split=='test' rows found in {manifest_path}")

    logger.info("Evaluating %d held-out test samples", len(test_rows))
    test_res = _eval_samples(test_rows, root, config)

    robustness = {
        "JPEG Q=90": _eval_samples(test_rows, root, config, _make_jpeg_transform(90)),
        "JPEG Q=75": _eval_samples(test_rows, root, config, _make_jpeg_transform(75)),
        "JPEG Q=50": _eval_samples(test_rows, root, config, _make_jpeg_transform(50)),
        "Resize 75%": _eval_samples(test_rows, root, config, _make_resize_transform(0.75)),
        "Resize 50%": _eval_samples(test_rows, root, config, _make_resize_transform(0.50)),
        "Gaussian Blur (r=1.5)": _eval_samples(test_rows, root, config, _make_blur_transform(1.5)),
    }

    results = {
        "mode": "external",
        "manifest_path": str(manifest_path),
        "config_path": str(config_path),
        "test": test_res,
        "robustness": robustness,
    }
    json_out.parent.mkdir(parents=True, exist_ok=True)
    json_out.write_text(json.dumps(results, indent=2), encoding="utf-8")
    md_out.write_text(render_calibration_report(results), encoding="utf-8")
    logger.info("Wrote %s and %s", json_out, md_out)
    return results


# TRACE: Main — entry, exit, duration, and errors are logged.
@log_call(LOG)
def main() -> int:
    """Main. Logs entry, exit, duration, and errors."""
    configure_logging()
    parser = argparse.ArgumentParser(description="Run Step 3 held-out L-FDIE evaluation.")
    parser.add_argument("manifest", nargs="?", type=Path, default=DEFAULT_MANIFEST)
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG)
    parser.add_argument("--data-root", type=Path, default=None)
    parser.add_argument("--json-out", type=Path, default=DEFAULT_JSON_OUT)
    parser.add_argument("--md-out", type=Path, default=DEFAULT_MD_OUT)
    args = parser.parse_args()
    run_evaluation(
        manifest_path=args.manifest,
        config_path=args.config,
        data_root=args.data_root,
        json_out=args.json_out,
        md_out=args.md_out,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
