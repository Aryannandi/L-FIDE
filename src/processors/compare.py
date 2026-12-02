"""Side-by-side two-image comparison processor.

Computes cryptographic identity comparison, metadata differences,
pixel-level absolute difference maps, PSNR, and RGB histogram correlation
on derived copies. Never modifies original evidence files.
"""

from __future__ import annotations
# MODULE LOG: src/processors/compare.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import math
from pathlib import Path
from typing import Any

import cv2
import numpy as np
from PIL import Image

from src.processors.image_forensics import _encode_bgr_png_data_uri
from src.processors.metadata import compute_sha256, extract_image_metadata


# TRACE: Internal helper: decode bgr — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _decode_bgr(path: str) -> np.ndarray:
    """Internal helper: decode bgr. Logs entry, exit, duration, and errors."""
    image = cv2.imread(path, cv2.IMREAD_COLOR)
    if image is not None:
        return image
    with Image.open(path) as pil_img:
        return cv2.cvtColor(np.asarray(pil_img.convert("RGB")), cv2.COLOR_RGB2BGR)


# TRACE: Internal helper: histogram correlation — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _histogram_correlation(img_a: np.ndarray, img_b: np.ndarray) -> float:
    """Internal helper: histogram correlation. Logs entry, exit, duration, and errors."""
    corrs = []
    for ch in range(3):
        hist_a = cv2.calcHist([img_a], [ch], None, [256], [0, 256])
        hist_b = cv2.calcHist([img_b], [ch], None, [256], [0, 256])
        cv2.normalize(hist_a, hist_a)
        cv2.normalize(hist_b, hist_b)
        corrs.append(float(cv2.compareHist(hist_a, hist_b, cv2.HISTCMP_CORREL)))
    return float(sum(corrs) / len(corrs))


# TRACE: Compare images — entry, exit, duration, and errors are logged.
@log_call(LOG)
def compare_images(
    path_a: str,
    path_b: str,
    *,
    name_a: str | None = None,
    name_b: str | None = None,
) -> dict[str, Any]:
    """Compare two images mathematically and visually on derived copies."""

    pa = Path(path_a)
    pb = Path(path_b)
    if not pa.exists() or not pb.exists():
        raise FileNotFoundError("Both image files must exist for comparison.")

    sha_a = compute_sha256(str(pa))
    sha_b = compute_sha256(str(pb))
    size_a = pa.stat().st_size
    size_b = pb.stat().st_size

    meta_a = extract_image_metadata(str(pa))
    meta_b = extract_image_metadata(str(pb))

    img_a = _decode_bgr(str(pa))
    img_b = _decode_bgr(str(pb))

    ha, wa = img_a.shape[:2]
    hb, wb = img_b.shape[:2]
    dimensions_matched = (wa == wb) and (ha == hb)
    resized_b = False

    if not dimensions_matched:
        img_b_aligned = cv2.resize(img_b, (wa, ha), interpolation=cv2.INTER_AREA)
        resized_b = True
    else:
        img_b_aligned = img_b

    diff = cv2.absdiff(img_a, img_b_aligned)
    diff_float = diff.astype(np.float32)

    mean_abs_diff = float(np.mean(diff_float))
    max_abs_diff = float(np.max(diff_float))
    nonzero_ratio = float(np.count_nonzero(diff) / diff.size)

    mse = float(np.mean(diff_float ** 2))
    rmse = math.sqrt(mse)
    psnr = None if mse == 0.0 else round(10.0 * math.log10((255.0 ** 2) / mse), 4)

    hist_corr = _histogram_correlation(img_a, img_b_aligned)

    # Difference heatmap (MAGMA) & amplified difference visualization
    diff_gray = cv2.cvtColor(diff, cv2.COLOR_BGR2GRAY)
    diff_heat = cv2.applyColorMap(diff_gray, cv2.COLORMAP_MAGMA)

    if max_abs_diff > 0:
        scale = 255.0 / max_abs_diff
        amplified = np.clip(diff_float * scale, 0, 255).astype(np.uint8)
    else:
        amplified = diff.copy()
    amplified_heat = cv2.applyColorMap(
        cv2.cvtColor(amplified, cv2.COLOR_BGR2GRAY),
        cv2.COLORMAP_INFERNO,
    )

    uri_a, viz_w, viz_h = _encode_bgr_png_data_uri(img_a, max_dim=1000)
    uri_b, _, _ = _encode_bgr_png_data_uri(img_b_aligned, max_dim=1000)
    diff_uri, _, _ = _encode_bgr_png_data_uri(diff_heat, max_dim=1000)
    amp_uri, _, _ = _encode_bgr_png_data_uri(amplified_heat, max_dim=1000)

    # Compare tracked metadata values
    meta_diffs = []
    for field in ("make", "model", "software", "datetime_original", "datetime", "orientation"):
        va = meta_a.get(field)
        vb = meta_b.get(field)
        if va != vb:
            meta_diffs.append({"field": field, "file_a": va, "file_b": vb})

    return {
        "file_a": {
            "filename": name_a or pa.name,
            "sha256": sha_a,
            "size_bytes": size_a,
            "image_info": meta_a.get("image_info"),
        },
        "file_b": {
            "filename": name_b or pb.name,
            "sha256": sha_b,
            "size_bytes": size_b,
            "image_info": meta_b.get("image_info"),
        },
        "identical_bytes": sha_a == sha_b,
        "dimensions_matched": dimensions_matched,
        "resized_for_comparison": resized_b,
        "metrics": {
            "mean_abs_diff": round(mean_abs_diff, 4),
            "max_abs_diff": round(max_abs_diff, 4),
            "nonzero_diff_ratio": round(nonzero_ratio, 6),
            "rmse": round(rmse, 4),
            "psnr_db": psnr,
            "rgb_histogram_correlation": round(hist_corr, 6),
        },
        "metadata_differences": meta_diffs,
        "visualizations": {
            "width": viz_w,
            "height": viz_h,
            "image_a_base64": uri_a,
            "image_b_base64": uri_b,
            "diff_map_base64": diff_uri,
            "amplified_diff_base64": amp_uri,
        },
        "limitations": [
            "Mathematical pixel and histogram differences measure similarity only.",
            "Comparison results do not establish which file is original or whether changes are malicious.",
            "Resizing or recompression between two legitimate copies produces widespread pixel differences.",
        ],
    }
