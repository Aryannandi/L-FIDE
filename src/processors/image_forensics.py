"""Multi-signal deterministic & experimental image forensic visualizations.

All processors operate strictly on in-memory arrays / derived copies and
never modify original evidence files. Findings are experimental indicators
for human review and never standalone proof of manipulation.
"""

from __future__ import annotations
# MODULE LOG: src/processors/image_forensics.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import base64
from collections import defaultdict

import cv2
import numpy as np


VISUALIZATION_MAX_DIM = 1200


# TRACE: Internal helper: encode bgr png data uri — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _encode_bgr_png_data_uri(
    image_bgr: np.ndarray,
    max_dim: int = VISUALIZATION_MAX_DIM,
) -> tuple[str, int, int]:
    """Encode a derived BGR image as a base64 PNG data URI."""

    height, width = image_bgr.shape[:2]
    viz = image_bgr

    if max(width, height) > max_dim:
        scale = max_dim / float(max(width, height))
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        viz = cv2.resize(image_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)

    ok, encoded = cv2.imencode(".png", viz)
    if not ok:
        raise ValueError("Failed to encode PNG visualization")

    b64 = base64.b64encode(encoded.tobytes()).decode("ascii")
    return f"data:image/png;base64,{b64}", int(viz.shape[1]), int(viz.shape[0])


# TRACE: Internal helper: to gray — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _to_gray(image: np.ndarray) -> np.ndarray:
    """Internal helper: to gray. Logs entry, exit, duration, and errors."""
    if len(image.shape) == 3:
        return cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    return image


# TRACE: Analyze noise residual — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_noise_residual(
    image: np.ndarray,
    tile_size: int = 128,
    max_regions: int = 5,
) -> dict:
    """Estimate local noise-residual inconsistency via edge-masked Immerkaer filter.

    Uses the 3x3 zero-mean Immerkaer noise operator while masking strong Sobel
    edges so ordinary outlines/text do not masquerade as sensor noise spikes.
    Smooth sky and heavy textures can still differ; findings are experimental.
    """

    gray = _to_gray(image).astype(np.float32)
    height, width = gray.shape[:2]

    # Immerkaer 3x3 high-pass noise kernel (cancels linear gradients)
    kernel = np.array([[1.0, -2.0, 1.0], [-2.0, 4.0, -2.0], [1.0, -2.0, 1.0]], dtype=np.float32)
    residual = np.abs(cv2.filter2D(gray, cv2.CV_32F, kernel)) / 6.0

    # Suppress strong edges so sharp text/outlines don't cause false noise spikes
    gx = cv2.Sobel(gray, cv2.CV_32F, 1, 0, ksize=3)
    gy = cv2.Sobel(gray, cv2.CV_32F, 0, 1, ksize=3)
    grad = np.hypot(gx, gy)
    edge_thresh = max(40.0, 2.2 * float(np.median(grad)))
    smooth_mask = grad <= edge_thresh

    global_smooth = residual[smooth_mask] if np.any(smooth_mask) else residual.ravel()
    global_noise_std = float(np.std(global_smooth))

    # Adapt tile size so smaller images still produce a meaningful grid.
    effective_tile = max(32, min(int(tile_size), max(32, min(width, height) // 4)))

    tiles = []
    for y in range(0, height, effective_tile):
        for x in range(0, width, effective_tile):
            tw = min(effective_tile, width - x)
            th = min(effective_tile, height - y)
            if tw < 16 or th < 16:
                continue
            patch_res = residual[y:y + th, x:x + tw]
            patch_smooth = smooth_mask[y:y + th, x:x + tw]
            smooth_frac = float(np.mean(patch_smooth))
            if smooth_frac < 0.25:
                continue
            vals = patch_res[patch_smooth]
            tiles.append({
                "x": int(x),
                "y": int(y),
                "width": int(tw),
                "height": int(th),
                "noise_std": float(np.std(vals)),
                "noise_mean": float(np.mean(vals)),
            })

    if len(tiles) < 4:
        return {
            "method": "edge_masked_immerkaer_noise_inconsistency",
            "validated": False,
            "global_noise_std": round(global_noise_std, 4),
            "median_tile_noise_std": round(global_noise_std, 4),
            "tile_size": effective_tile,
            "tile_count": len(tiles),
            "outlier_tile_count": 0,
            "candidate_regions": [],
            "noise_map_base64": None,
            "note": "Too few non-edge tiles for reliable noise-residual comparison.",
        }

    stds = np.asarray([t["noise_std"] for t in tiles], dtype=np.float64)
    median_std = float(np.median(stds))
    mad = float(np.median(np.abs(stds - median_std)))
    # Floor scale to prevent tiny fluctuations in clean images from inflating z-scores
    scale = max(1.4826 * mad, 0.75)

    candidate_regions = []
    heat_grid = np.zeros((height, width), dtype=np.float32)

    for tile in tiles:
        z_score = abs(tile["noise_std"] - median_std) / scale
        ratio = tile["noise_std"] / max(median_std, 0.25)
        tile["deviation"] = round(float(z_score), 4)
        norm = float(np.clip(z_score / 4.5, 0.0, 1.0))
        x, y, tw, th = tile["x"], tile["y"], tile["width"], tile["height"]
        heat_grid[y:y + th, x:x + tw] = norm
        if z_score >= 3.2 and (ratio >= 1.65 or ratio <= 0.45):
            candidate_regions.append({
                "x": x,
                "y": y,
                "width": tw,
                "height": th,
                "score": round(float(z_score), 4),
                "noise_std": round(tile["noise_std"], 4),
            })

    candidate_regions.sort(key=lambda r: r["score"], reverse=True)
    top_regions = candidate_regions[:max_regions]

    # Smooth heatmap overlay on dimmed grayscale background
    smooth = cv2.GaussianBlur(heat_grid, (0, 0), sigmaX=max(8.0, effective_tile * 0.18))
    colored = cv2.applyColorMap(
        np.clip(smooth * 255.0, 0, 255).astype(np.uint8),
        cv2.COLORMAP_INFERNO,
    )
    base_bgr = cv2.cvtColor(gray.astype(np.uint8), cv2.COLOR_GRAY2BGR) if len(image.shape) == 2 else image
    blended = cv2.addWeighted(base_bgr, 0.45, colored, 0.55, 0.0)

    for idx, region in enumerate(top_regions, start=1):
        rx, ry, rw, rh = region["x"], region["y"], region["width"], region["height"]
        cv2.rectangle(blended, (rx, ry), (rx + rw, ry + rh), (0, 220, 255), 2)
        cv2.putText(
            blended,
            f"N{idx}:{region['score']:.1f}",
            (rx + 4, max(ry + 16, 16)),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.45,
            (0, 220, 255),
            1,
            cv2.LINE_AA,
        )

    noise_uri, viz_w, viz_h = _encode_bgr_png_data_uri(blended)

    return {
        "method": "edge_masked_immerkaer_noise_inconsistency",
        "validated": False,
        "global_noise_std": round(global_noise_std, 4),
        "median_tile_noise_std": round(median_std, 4),
        "tile_size": effective_tile,
        "tile_count": len(tiles),
        "outlier_tile_count": len(candidate_regions),
        "candidate_regions": top_regions,
        "noise_map_base64": noise_uri,
        "visualization_width": viz_w,
        "visualization_height": viz_h,
        "note": (
            "Experimental edge-masked Immerkaer noise residual map. Smooth sky, blur, "
            "and dense textures can still differ; outliers are for human inspection "
            "only and are not proof of manipulation."
        ),
    }


# TRACE: Internal helper: patch ncc — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _patch_ncc(gray: np.ndarray, pt1: tuple[float, float], pt2: tuple[float, float], half: int = 12) -> float | None:
    """Compute normalized cross-correlation of two textured patches around matched points."""

    h, w = gray.shape[:2]
    x1, y1 = int(round(pt1[0])), int(round(pt1[1]))
    x2, y2 = int(round(pt2[0])), int(round(pt2[1]))

    if (
        x1 - half < 0 or y1 - half < 0 or x1 + half >= w or y1 + half >= h
        or x2 - half < 0 or y2 - half < 0 or x2 + half >= w or y2 + half >= h
    ):
        return None

    p1 = gray[y1 - half:y1 + half + 1, x1 - half:x1 + half + 1].astype(np.float32)
    p2 = gray[y2 - half:y2 + half + 1, x2 - half:x2 + half + 1].astype(np.float32)

    s1 = float(np.std(p1))
    s2 = float(np.std(p2))
    if s1 < 8.0 or s2 < 8.0:
        return None

    ncc = float(np.mean((p1 - np.mean(p1)) * (p2 - np.mean(p2))) / (s1 * s2))
    return ncc


# TRACE: Analyze pca — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_pca(image: np.ndarray) -> dict:
    """Compute RGB Principal Component Analysis (PCA) projection on CPU."""
    bgr = cv2.cvtColor(image, cv2.COLOR_GRAY2BGR) if len(image.shape) == 2 else image
    h, w = bgr.shape[:2]
    max_dim = 1024
    if max(h, w) > max_dim:
        scale = max_dim / float(max(h, w))
        bgr = cv2.resize(bgr, (max(1, int(w * scale)), max(1, int(h * scale))), interpolation=cv2.INTER_AREA)
    flat = bgr.reshape(-1, 3).astype(np.float32)
    centered = flat - flat.mean(axis=0, keepdims=True)
    cov = np.cov(centered, rowvar=False)
    eigvals, eigvecs = np.linalg.eigh(cov)
    order = np.argsort(eigvals)[::-1]
    proj = centered @ eigvecs[:, order]
    for c in range(3):
        col = proj[:, c]
        lo, hi = float(col.min()), float(col.max())
        proj[:, c] = ((col - lo) / (hi - lo) * 255.0) if hi > lo else 0.0
    pca_img = np.clip(proj.reshape(bgr.shape), 0, 255).astype(np.uint8)
    viz_uri, viz_w, viz_h = _encode_bgr_png_data_uri(pca_img)
    return {
        "method": "rgb_pca_projection",
        "explained_variance": [round(float(v), 2) for v in eigvals[order]],
        "pca_image_base64": viz_uri,
        "visualization_width": viz_w,
        "visualization_height": viz_h,
    }


def analyze_copy_move(
    image: np.ndarray,
    max_features: int = 2500,
    min_spatial_distance: float = 32.0,
    max_descriptor_distance: int = 28,
) -> dict:
    """Search for geometrically consistent duplicated patches using ORB + patch NCC.

    Requires consistent translation shift vectors AND pixel-level patch
    correlation (NCC >= 0.88 on non-flat patches) to suppress false positives
    from coincidental corner similarities.
    """

    height, width = image.shape[:2]
    gray = _to_gray(image)

    work_max = 1280
    scale = 1.0
    work_gray = gray
    work_bgr = cv2.cvtColor(gray, cv2.COLOR_GRAY2BGR) if len(image.shape) == 2 else image.copy()

    if max(width, height) > work_max:
        scale = work_max / float(max(width, height))
        new_w = max(1, int(round(width * scale)))
        new_h = max(1, int(round(height * scale)))
        work_gray = cv2.resize(gray, (new_w, new_h), interpolation=cv2.INTER_AREA)
        work_bgr = cv2.resize(work_bgr, (new_w, new_h), interpolation=cv2.INTER_AREA)

    orb = cv2.ORB_create(nfeatures=max_features)
    keypoints, descriptors = orb.detectAndCompute(work_gray, None)

    if descriptors is None or len(keypoints) < 4:
        viz_uri, viz_w, viz_h = _encode_bgr_png_data_uri(work_bgr)
        return {
            "method": "orb_keypoint_copymove",
            "validated": False,
            "keypoint_count": len(keypoints) if keypoints else 0,
            "raw_match_count": 0,
            "cluster_count": 0,
            "candidate_clusters": [],
            "candidate_regions": [],
            "copymove_map_base64": viz_uri,
            "visualization_width": viz_w,
            "visualization_height": viz_h,
            "note": "Too few keypoints for copy-move matching.",
        }

    matcher = cv2.BFMatcher(cv2.NORM_HAMMING, crossCheck=False)
    knn = matcher.knnMatch(descriptors, descriptors, k=4)

    seen_pairs: set[tuple[int, int]] = set()
    raw_matches = []
    min_dist_sq = min_spatial_distance ** 2

    for match_group in knn:
        for m in match_group:
            if m.queryIdx == m.trainIdx:
                continue
            if m.distance > max_descriptor_distance:
                continue
            pair = (min(m.queryIdx, m.trainIdx), max(m.queryIdx, m.trainIdx))
            if pair in seen_pairs:
                continue

            pt1 = keypoints[pair[0]].pt
            pt2 = keypoints[pair[1]].pt
            dx = pt2[0] - pt1[0]
            dy = pt2[1] - pt1[1]
            if (dx * dx + dy * dy) < min_dist_sq:
                continue

            ncc = _patch_ncc(work_gray, pt1, pt2, half=12)
            if ncc is None or ncc < 0.88:
                continue

            seen_pairs.add(pair)
            raw_matches.append((pt1, pt2, dx, dy, float(m.distance), ncc))

    # Group matches with consistent shift vectors (8 px quantized bin).
    bin_size = 8.0
    bins: dict[tuple[int, int], list] = defaultdict(list)
    for item in raw_matches:
        _, _, dx, dy, _, _ = item
        key = (int(round(dx / bin_size)), int(round(dy / bin_size)))
        bins[key].append(item)

    candidate_clusters = []
    drawn_matches = []

    inv_scale = 1.0 / scale
    for shift_bin, items in sorted(bins.items(), key=lambda kv: len(kv[1]), reverse=True):
        if len(items) < 5:
            continue

        pts_a = np.asarray([it[0] for it in items], dtype=np.float32) * inv_scale
        pts_b = np.asarray([it[1] for it in items], dtype=np.float32) * inv_scale

        ax1, ay1 = np.min(pts_a, axis=0)
        ax2, ay2 = np.max(pts_a, axis=0)
        bx1, by1 = np.min(pts_b, axis=0)
        bx2, by2 = np.max(pts_b, axis=0)

        # Require a 2D patch span (suppresses 1D repetitive line/border patterns)
        if min(ax2 - ax1, ay2 - ay1) < 12 or min(bx2 - bx1, by2 - by1) < 12:
            continue

        mean_ncc = float(np.mean([it[5] for it in items]))
        if mean_ncc < 0.91:
            continue

        drawn_matches.extend(items)
        candidate_clusters.append({
            "match_count": len(items),
            "mean_patch_ncc": round(mean_ncc, 4),
            "mean_shift_dx": round(float(np.mean([it[2] for it in items]) * inv_scale), 2),
            "mean_shift_dy": round(float(np.mean([it[3] for it in items]) * inv_scale), 2),
            "region_a": {
                "x": int(ax1),
                "y": int(ay1),
                "width": max(1, int(ax2 - ax1)),
                "height": max(1, int(ay2 - ay1)),
            },
            "region_b": {
                "x": int(bx1),
                "y": int(by1),
                "width": max(1, int(bx2 - bx1)),
                "height": max(1, int(by2 - by1)),
            },
        })
        if len(candidate_clusters) >= 6:
            break

    # List of {x, y, w, h} bounding boxes for matched clusters.
    # One box per cluster, enclosing both matched regions (source + destination).
    candidate_regions = []
    for cluster in candidate_clusters:
        region_a = cluster["region_a"]
        region_b = cluster["region_b"]
        x1 = min(region_a["x"], region_b["x"])
        y1 = min(region_a["y"], region_b["y"])
        x2 = max(region_a["x"] + region_a["width"], region_b["x"] + region_b["width"])
        y2 = max(region_a["y"] + region_a["height"], region_b["y"] + region_b["height"])
        candidate_regions.append({
            "x": int(x1),
            "y": int(y1),
            "w": max(1, int(x2 - x1)),
            "h": max(1, int(y2 - y1)),
        })

    # Draw clustered matches on a darkened copy so links stand out clearly
    overlay = (work_bgr.astype(np.float32) * 0.72).astype(np.uint8)
    for pt1, pt2, _, _, _, _ in drawn_matches[:150]:
        p1 = (int(round(pt1[0])), int(round(pt1[1])))
        p2 = (int(round(pt2[0])), int(round(pt2[1])))
        cv2.line(overlay, p1, p2, (0, 220, 120), 1, cv2.LINE_AA)
        cv2.circle(overlay, p1, 3, (40, 165, 255), -1)
        cv2.circle(overlay, p2, 3, (0, 220, 255), -1)

    viz_uri, viz_w, viz_h = _encode_bgr_png_data_uri(overlay)

    return {
        "method": "orb_keypoint_copymove",
        "validated": False,
        "keypoint_count": len(keypoints),
        "raw_match_count": len(raw_matches),
        "cluster_count": len(candidate_clusters),
        "candidate_clusters": candidate_clusters,
        "candidate_regions": candidate_regions,
        "copymove_map_base64": viz_uri,
        "visualization_width": viz_w,
        "visualization_height": viz_h,
        "note": (
            "Experimental ORB + patch-NCC copy-move indicator. Clustered matches "
            "indicate geometrically and photometrically similar regions, which can "
            "arise from cloning or identical repetitive structures (windows, tiles)."
        ),
    }


# TRACE: Analyze frequency and channels — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_frequency_and_channels(image: np.ndarray) -> dict:
    """Compute a 2D FFT log-magnitude spectrum and RGB/YCrCb channel stats."""

    gray = _to_gray(image)
    max_fft_dim = 512
    h, w = gray.shape[:2]
    work = gray
    if max(h, w) > max_fft_dim:
        scale = max_fft_dim / float(max(h, w))
        work = cv2.resize(
            gray,
            (max(8, int(round(w * scale))), max(8, int(round(h * scale)))),
            interpolation=cv2.INTER_AREA,
        )

    f = np.fft.fft2(work.astype(np.float32))
    fshift = np.fft.fftshift(f)
    magnitude = np.log1p(np.abs(fshift))

    fh, fw = magnitude.shape
    cy, cx = fh // 2, fw // 2
    yy, xx = np.ogrid[:fh, :fw]
    radius = np.sqrt((yy - cy) ** 2 + (xx - cx) ** 2)
    max_r = max(1.0, float(min(cy, cx)))

    total_energy = float(np.sum(magnitude)) or 1.0
    low_ratio = float(np.sum(magnitude[radius <= 0.2 * max_r]) / total_energy)
    mid_ratio = float(np.sum(magnitude[(radius > 0.2 * max_r) & (radius <= 0.6 * max_r)]) / total_energy)
    high_ratio = float(np.sum(magnitude[radius > 0.6 * max_r]) / total_energy)

    m_min, m_max = float(np.min(magnitude)), float(np.max(magnitude))
    if m_max > m_min:
        norm = ((magnitude - m_min) / (m_max - m_min) * 255.0).astype(np.uint8)
    else:
        norm = np.zeros_like(magnitude, dtype=np.uint8)

    fft_colored = cv2.applyColorMap(norm, cv2.COLORMAP_VIRIDIS)
    fft_uri, viz_w, viz_h = _encode_bgr_png_data_uri(fft_colored, max_dim=512)

    channel_stats: dict[str, dict[str, float]] = {}
    if len(image.shape) == 3 and image.shape[2] >= 3:
        b, g, r = cv2.split(image[:, :, :3])
        for name, ch in (("red", r), ("green", g), ("blue", b)):
            channel_stats[name] = {
                "mean": round(float(np.mean(ch)), 3),
                "std": round(float(np.std(ch)), 3),
            }
        ycrcb = cv2.cvtColor(image[:, :, :3], cv2.COLOR_BGR2YCrCb)
        y_ch, cr_ch, cb_ch = cv2.split(ycrcb)
        for name, ch in (("luminance_y", y_ch), ("chroma_cr", cr_ch), ("chroma_cb", cb_ch)):
            channel_stats[name] = {
                "mean": round(float(np.mean(ch)), 3),
                "std": round(float(np.std(ch)), 3),
            }
    else:
        channel_stats["grayscale"] = {
            "mean": round(float(np.mean(gray)), 3),
            "std": round(float(np.std(gray)), 3),
        }

    return {
        "method": "fft2d_spectrum_and_channels",
        "fft_image_base64": fft_uri,
        "visualization_width": viz_w,
        "visualization_height": viz_h,
        "radial_energy": {
            "low_freq_ratio": round(low_ratio, 4),
            "mid_freq_ratio": round(mid_ratio, 4),
            "high_freq_ratio": round(high_ratio, 4),
        },
        "channels": channel_stats,
        "note": (
            "Descriptive 2D frequency spectrum and color-channel statistics. "
            "Periodic spikes can indicate resampling or grid compression, not "
            "proof of manipulation."
        ),
    }
