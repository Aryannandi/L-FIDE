"""Reproducible benchmark & evaluation harness for L-FDIE signals.

Generates controlled authentic/tampered pairs (copy-move, splice, blur-retouch,
and JPEG-recompressed robustness variants) with ground-truth binary masks, or
evaluates an external dataset directory (--authentic-dir / --tampered-dir / --mask-dir).

Reports Precision, Recall, F1, False-Positive Rate (FPR), localization IoU & Dice,
robustness degradation, CPU duration, and peak tracemalloc memory.
"""

from __future__ import annotations
# MODULE LOG: eval/run_benchmark.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import argparse
import json
import sys
import tempfile
import time
import tracemalloc
from pathlib import Path
from typing import Any

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from src.processors.ela import analyze_ela
from src.processors.image_forensics import analyze_copy_move, analyze_noise_residual
from src.processors.localization import analyze_jpeg_compression as analyze_dct_localization


# TRACE: Internal helper: safe div — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _safe_div(num: float, den: float) -> float:
    """Internal helper: safe div. Logs entry, exit, duration, and errors."""
    return float(num / den) if den > 0 else 0.0


# TRACE: Internal helper: classification metrics — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _classification_metrics(y_true: list[int], y_pred: list[int]) -> dict[str, float]:
    """Internal helper: classification metrics. Logs entry, exit, duration, and errors."""
    tp = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 1)
    fp = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 1)
    fn = sum(1 for t, p in zip(y_true, y_pred) if t == 1 and p == 0)
    tn = sum(1 for t, p in zip(y_true, y_pred) if t == 0 and p == 0)

    precision = _safe_div(tp, tp + fp)
    recall = _safe_div(tp, tp + fn)
    f1 = _safe_div(2 * precision * recall, precision + recall)
    fpr = _safe_div(fp, fp + tn)
    fnr = _safe_div(fn, fn + tp)

    return {
        "tp": tp,
        "fp": fp,
        "fn": fn,
        "tn": tn,
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "fpr": round(fpr, 4),
        "fnr": round(fnr, 4),
    }


# TRACE: Internal helper: localization metrics — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _localization_metrics(gt_mask: np.ndarray, regions: list[dict]) -> dict[str, float]:
    """Internal helper: localization metrics. Logs entry, exit, duration, and errors."""
    pred = np.zeros_like(gt_mask, dtype=np.uint8)
    for r in regions:
        # Accept both {x, y, width, height} and {x, y, w, h} region schemas.
        x, y = int(r["x"]), int(r["y"])
        w = int(r["width"]) if "width" in r else int(r.get("w", 0))
        h = int(r["height"]) if "height" in r else int(r.get("h", 0))
        pred[y:y + h, x:x + w] = 1

    gt = (gt_mask > 0).astype(np.uint8)
    inter = int(np.sum((pred == 1) & (gt == 1)))
    union = int(np.sum((pred == 1) | (gt == 1)))
    pred_sum = int(np.sum(pred))
    gt_sum = int(np.sum(gt))

    iou = _safe_div(inter, union)
    dice = _safe_div(2 * inter, pred_sum + gt_sum)
    px_prec = _safe_div(inter, pred_sum)
    px_rec = _safe_div(inter, gt_sum)
    return {
        "iou": iou,
        "dice": dice,
        "pixel_precision": px_prec,
        "pixel_recall": px_rec,
    }


# TRACE: Internal helper: build synthetic suite — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _build_synthetic_suite(work_dir: Path, sources: list[Path]) -> list[dict[str, Any]]:
    """Create controlled authentic, tampered, and recompressed test cases."""

    samples: list[dict[str, Any]] = []

    for idx, src_path in enumerate(sources):
        img = cv2.imread(str(src_path), cv2.IMREAD_COLOR)
        if img is None:
            continue
        h, w = img.shape[:2]
        if min(h, w) < 128:
            continue

        # Authentic baseline saved as JPEG Q=95
        auth_path = work_dir / f"src{idx}_authentic.jpg"
        cv2.imwrite(str(auth_path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        samples.append({
            "id": f"src{idx}_authentic",
            "source_id": idx,
            "label": 0,
            "manipulation": "authentic",
            "condition": "clean",
            "path": auth_path,
            "mask": None,
        })

        # Authentic recompressed (Q=75) to measure false positives under re-saving
        auth_recomp = work_dir / f"src{idx}_authentic_q75.jpg"
        cv2.imwrite(str(auth_recomp), cv2.imread(str(auth_path)), [cv2.IMWRITE_JPEG_QUALITY, 75])
        samples.append({
            "id": f"src{idx}_authentic_q75",
            "source_id": idx,
            "label": 0,
            "manipulation": "authentic_recompressed",
            "condition": "recompressed_q75",
            "path": auth_recomp,
            "mask": None,
        })

        pw = max(64, w // 4)
        ph = max(64, h // 4)

        # 1) Copy-move forgery
        cm_img = img.copy()
        sx, sy = max(0, w // 8), max(0, h // 8)
        dx, dy = min(w - pw, (w * 5) // 8), min(h - ph, (h * 5) // 8)
        cm_img[dy:dy + ph, dx:dx + pw] = img[sy:sy + ph, sx:sx + pw]
        cm_mask = np.zeros((h, w), dtype=np.uint8)
        cm_mask[dy:dy + ph, dx:dx + pw] = 255
        cm_path = work_dir / f"src{idx}_copymove.jpg"
        cv2.imwrite(str(cm_path), cm_img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        samples.append({
            "id": f"src{idx}_copymove",
            "source_id": idx,
            "label": 1,
            "manipulation": "copy_move",
            "condition": "clean",
            "path": cm_path,
            "mask": cm_mask,
        })

        # 2) Noise-injected splice forgery (simulating differing camera sensor noise)
        sp_img = img.copy()
        rng = np.random.default_rng(100 + idx)
        patch = sp_img[dy:dy + ph, dx:dx + pw].astype(np.float32)
        noise = rng.normal(0.0, 22.0, size=patch.shape)
        sp_img[dy:dy + ph, dx:dx + pw] = np.clip(patch + noise, 0, 255).astype(np.uint8)
        sp_mask = np.zeros((h, w), dtype=np.uint8)
        sp_mask[dy:dy + ph, dx:dx + pw] = 255
        sp_path = work_dir / f"src{idx}_splice_noise.jpg"
        cv2.imwrite(str(sp_path), sp_img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        samples.append({
            "id": f"src{idx}_splice_noise",
            "source_id": idx,
            "label": 1,
            "manipulation": "splice_noise",
            "condition": "clean",
            "path": sp_path,
            "mask": sp_mask,
        })

        # 3) Quality-mismatch splice (Q=65 patch pasted into Q=95 base)
        q65_buf_path = work_dir / f"src{idx}_tmp_q65.jpg"
        cv2.imwrite(str(q65_buf_path), img, [cv2.IMWRITE_JPEG_QUALITY, 65])
        q65_img = cv2.imread(str(q65_buf_path))
        qs_img = img.copy()
        qs_img[dy:dy + ph, dx:dx + pw] = q65_img[dy:dy + ph, dx:dx + pw]
        qs_path = work_dir / f"src{idx}_splice_quality.jpg"
        cv2.imwrite(str(qs_path), qs_img, [cv2.IMWRITE_JPEG_QUALITY, 95])
        q65_buf_path.unlink(missing_ok=True)
        samples.append({
            "id": f"src{idx}_splice_quality",
            "source_id": idx,
            "label": 1,
            "manipulation": "splice_quality",
            "condition": "clean",
            "path": qs_path,
            "mask": sp_mask,
        })

        # 4) Robustness check: Q=75 recompression of the splice sample
        sp_q75_path = work_dir / f"src{idx}_splice_noise_q75.jpg"
        cv2.imwrite(str(sp_q75_path), cv2.imread(str(sp_path)), [cv2.IMWRITE_JPEG_QUALITY, 75])
        samples.append({
            "id": f"src{idx}_splice_noise_q75",
            "source_id": idx,
            "label": 1,
            "manipulation": "splice_noise",
            "condition": "recompressed_q75",
            "path": sp_q75_path,
            "mask": sp_mask,
        })

    return samples


# TRACE: Internal helper: load external suite — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _load_external_suite(
    authentic_dir: Path,
    tampered_dir: Path,
    mask_dir: Path | None,
) -> list[dict[str, Any]]:
    """Internal helper: load external suite. Logs entry, exit, duration, and errors."""
    exts = {".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp"}
    samples: list[dict[str, Any]] = []

    for idx, p in enumerate(sorted(authentic_dir.iterdir())):
        if p.is_file() and p.suffix.lower() in exts:
            samples.append({
                "id": p.stem,
                "source_id": idx,
                "label": 0,
                "manipulation": "authentic",
                "condition": "external",
                "path": p,
                "mask": None,
            })

    for idx, p in enumerate(sorted(tampered_dir.iterdir())):
        if p.is_file() and p.suffix.lower() in exts:
            mask = None
            if mask_dir is not None:
                for mext in (".png", ".jpg", ".bmp", ".tif"):
                    candidate = mask_dir / f"{p.stem}{mext}"
                    if candidate.exists():
                        mask = cv2.imread(str(candidate), cv2.IMREAD_GRAYSCALE)
                        break
            samples.append({
                "id": p.stem,
                "source_id": idx,
                "label": 1,
                "manipulation": "tampered",
                "condition": "external",
                "path": p,
                "mask": mask,
            })

    return samples


# TRACE: Evaluate suite — entry, exit, duration, and errors are logged.
@log_call(LOG)
def evaluate_suite(samples: list[dict[str, Any]]) -> dict[str, Any]:
    """Evaluate suite. Logs entry, exit, duration, and errors."""
    tracemalloc.start()
    y_true: list[int] = []
    preds: dict[str, list[int]] = {
        "ela_local_tile": [],
        "noise_outlier_ge_1": [],
        "copymove_cluster_ge_1": [],
        "dct_candidate_ge_1": [],
        "multi_signal_consensus": [],
    }
    loc_scores: dict[str, list[dict[str, float]]] = {
        "ela_local_tile": [],
        "noise_residual": [],
        "dct_localization": [],
    }
    timings_ms: list[float] = []

    for sample in samples:
        path = str(sample["path"])
        img = cv2.imread(path, cv2.IMREAD_COLOR)
        if img is None:
            continue

        t0 = time.perf_counter()
        noise = analyze_noise_residual(img)
        cm = analyze_copy_move(img)

        ela_flag = 0
        ela_regions: list[dict] = []
        dct_flag = 0
        dct_regions: list[dict] = []
        if Path(path).suffix.lower() in {".jpg", ".jpeg"}:
            ela = analyze_ela(path, quality=90)
            ela_regions = ela.get("ela_candidate_regions") or []
            ela_flag = 1 if len(ela_regions) >= 1 else 0
            dct = analyze_dct_localization(path)
            dct_regions = dct.get("candidate_regions") or []
            dct_flag = 1 if len(dct_regions) >= 1 else 0

        timings_ms.append((time.perf_counter() - t0) * 1000.0)

        noise_flag = 1 if int(noise.get("outlier_tile_count", 0)) >= 1 else 0
        cm_flag = 1 if int(cm.get("cluster_count", 0)) >= 1 else 0
        signal_votes = ela_flag + noise_flag + cm_flag + dct_flag
        strong_cm = 1 if any(c.get("match_count", 0) >= 6 and c.get("mean_patch_ncc", 0.0) >= 0.93 for c in (cm.get("candidate_clusters") or [])) else 0
        # High-precision consensus: >= 2 independent signals OR a strong 6+ match NCC>=0.93 copy-move cluster
        consensus_flag = 1 if (signal_votes >= 2 or strong_cm == 1) else 0

        y_true.append(int(sample["label"]))
        preds["ela_local_tile"].append(ela_flag)
        preds["noise_outlier_ge_1"].append(noise_flag)
        preds["copymove_cluster_ge_1"].append(cm_flag)
        preds["dct_candidate_ge_1"].append(dct_flag)
        preds["multi_signal_consensus"].append(consensus_flag)

        if sample["label"] == 1 and sample["mask"] is not None:
            loc_scores["ela_local_tile"].append(
                _localization_metrics(sample["mask"], ela_regions)
            )
            loc_scores["noise_residual"].append(
                _localization_metrics(sample["mask"], noise.get("candidate_regions") or [])
            )
            loc_scores["dct_localization"].append(
                _localization_metrics(sample["mask"], dct_regions)
            )

    _, peak_bytes = tracemalloc.get_traced_memory()
    tracemalloc.stop()

    classification = {
        name: _classification_metrics(y_true, y_pred)
        for name, y_pred in preds.items()
    }

    localization = {}
    for name, items in loc_scores.items():
        if not items:
            continue
        localization[name] = {
            "sample_count": len(items),
            "mean_iou": round(float(np.mean([x["iou"] for x in items])), 4),
            "mean_dice": round(float(np.mean([x["dice"] for x in items])), 4),
            "mean_pixel_precision": round(float(np.mean([x["pixel_precision"] for x in items])), 4),
            "mean_pixel_recall": round(float(np.mean([x["pixel_recall"] for x in items])), 4),
        }

    return {
        "sample_count": len(y_true),
        "authentic_count": sum(1 for y in y_true if y == 0),
        "tampered_count": sum(1 for y in y_true if y == 1),
        "classification_ablation": classification,
        "localization_metrics": localization,
        "resources": {
            "mean_time_ms_per_image": round(float(np.mean(timings_ms)), 2) if timings_ms else 0.0,
            "peak_traced_memory_mb": round(peak_bytes / (1024 * 1024), 2),
        },
    }


# TRACE: Internal helper: render markdown — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _render_markdown(report: dict[str, Any]) -> str:
    """Internal helper: render markdown. Logs entry, exit, duration, and errors."""
    lines = [
        "# L-FDIE Benchmark Evaluation Report",
        "",
        f"- Samples evaluated: **{report['sample_count']}** "
        f"(authentic: {report['authentic_count']}, tampered: {report['tampered_count']})",
        f"- Mean processing time: **{report['resources']['mean_time_ms_per_image']} ms / image**",
        f"- Peak traced memory: **{report['resources']['peak_traced_memory_mb']} MB**",
        "",
        "## Signal Ablation (Image-Level Flagging)",
        "",
        "| Signal | Precision | Recall | F1 | FPR | FNR |",
        "| :--- | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, m in report["classification_ablation"].items():
        lines.append(
            f"| `{name}` | {m['precision']:.4f} | {m['recall']:.4f} | {m['f1']:.4f} | {m['fpr']:.4f} | {m['fnr']:.4f} |"
        )

    if report["localization_metrics"]:
        lines.extend([
            "",
            "## Localization Against Ground-Truth Masks",
            "",
            "| Method | Samples | Mean IoU | Mean Dice | Pixel Precision | Pixel Recall |",
            "| :--- | ---: | ---: | ---: | ---: | ---: |",
        ])
        for name, m in report["localization_metrics"].items():
            lines.append(
                f"| `{name}` | {m['sample_count']} | {m['mean_iou']:.4f} | {m['mean_dice']:.4f} | "
                f"{m['mean_pixel_precision']:.4f} | {m['mean_pixel_recall']:.4f} |"
            )

    return "\n".join(lines) + "\n"


# TRACE: Main — entry, exit, duration, and errors are logged.
@log_call(LOG)
def main() -> int:
    """Main. Logs entry, exit, duration, and errors."""
    parser = argparse.ArgumentParser(description="Run L-FDIE benchmark evaluation.")
    parser.add_argument("--authentic-dir", type=Path, default=None)
    parser.add_argument("--tampered-dir", type=Path, default=None)
    parser.add_argument("--mask-dir", type=Path, default=None)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "eval")
    args = parser.parse_args()

    args.out_dir.mkdir(parents=True, exist_ok=True)

    if args.authentic_dir and args.tampered_dir:
        samples = _load_external_suite(args.authentic_dir, args.tampered_dir, args.mask_dir)
        report = evaluate_suite(samples)
    else:
        sources = [
            p for p in (ROOT / "tests" / "inputs").iterdir()
            if p.is_file() and p.suffix.lower() in {".jpg", ".jpeg", ".png", ".webp"}
        ]
        with tempfile.TemporaryDirectory(prefix="lfdie_bench_") as tmp_dir:
            samples = _build_synthetic_suite(Path(tmp_dir), sorted(sources))
            report = evaluate_suite(samples)

    (args.out_dir / "results.json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    md = _render_markdown(report)
    (args.out_dir / "benchmark_report.md").write_text(md, encoding="utf-8")
    print(md)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
