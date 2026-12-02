# MODULE LOG: src/processors/ela.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)

import base64
import io

import numpy as np
from PIL import Image, ImageChops, ImageEnhance

from src.config import ELA_QUALITY


ELA_VISUALIZATION_MAX_DIMENSION = 1600

JPEG_GHOST_BLOCK_SIZE = 64


# TRACE: Internal helper: lanczos resampling — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _lanczos_resampling():
    """Return LANCZOS resampling enum, with fallback for older Pillow."""

    try:
        return Image.Resampling.LANCZOS
    except AttributeError:  # pragma: no cover - defensive for older Pillow
        return Image.LANCZOS


# TRACE: Internal helper: visualization data uri — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _visualization_data_uri(ela_map: Image.Image) -> tuple[str, int, int]:
    """
    Build a base64 PNG data URI from a *derived copy* of the ELA map.

    The original `ela_map` is left untouched for Python callers. If the
    map's largest dimension exceeds 1600 px, a copy is downscaled with
    LANCZOS while preserving aspect ratio.
    """

    viz = ela_map.copy()

    width, height = viz.size

    if max(width, height) > ELA_VISUALIZATION_MAX_DIMENSION:
        viz.thumbnail(
            (
                ELA_VISUALIZATION_MAX_DIMENSION,
                ELA_VISUALIZATION_MAX_DIMENSION,
            ),
            _lanczos_resampling(),
        )

    buffer = io.BytesIO()
    viz.save(buffer, format="PNG")

    encoded = base64.b64encode(buffer.getvalue()).decode("ascii")
    data_uri = f"data:image/png;base64,{encoded}"

    return data_uri, viz.width, viz.height


# TRACE: Analyze ela — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_ela(image_path: str, quality: int | None = None) -> dict:
    """
    Perform Error Level Analysis on a JPEG image.

    `quality` controls JPEG recompression quality; when None,
    `ELA_QUALITY` from src.config is used. Values are clamped
    to [1, 100].

    Returns residual measurements, the raw `ela_map` PIL Image
    (for Python callers), and a base64 PNG data-URI visualization
    suitable for UI transport.
    """

    used_quality = (
        ELA_QUALITY
        if quality is None
        else max(1, min(100, int(quality)))
    )

    # Load and normalize the image
    original = Image.open(image_path).convert("RGB")

    # Recompress the image in memory
    buffer = io.BytesIO()

    original.save(
        buffer,
        format="JPEG",
        quality=used_quality
    )

    buffer.seek(0)

    recompressed = Image.open(buffer).convert("RGB")

    # Calculate pixel-level differences
    difference = ImageChops.difference(
        original,
        recompressed
    )

    # Convert difference to NumPy for scoring
    difference_array = np.asarray(
        difference,
        dtype=np.float32
    )

    # Residual measurements
    mean_residual = float(
        np.mean(difference_array)
    )

    max_residual = float(
        np.max(difference_array)
    )

    nonzero_ratio = float(
        np.count_nonzero(difference_array)
        / difference_array.size
    )

    # Enhance the residual map so differences are visible
    if max_residual > 0:
        scale = 255.0 / max_residual

        ela_map = ImageEnhance.Brightness(
            difference
        ).enhance(scale)

    else:
        ela_map = difference.copy()

    # Derived visualization copy for UI transport (never mutates ela_map)
    ela_image_base64, visualization_width, visualization_height = (
        _visualization_data_uri(ela_map)
    )

    # Local 64x64 tile ELA statistics (catches localized quality differences
    # that barely move the global mean residual)
    tile_sz = 64
    h, w = difference_array.shape[:2]
    tile_means = []
    tile_coords = []
    for ty in range(0, h, tile_sz):
        for tx in range(0, w, tile_sz):
            tw = min(tile_sz, w - tx)
            th = min(tile_sz, h - ty)
            if tw < 16 or th < 16:
                continue
            tm = float(np.mean(difference_array[ty:ty + th, tx:tx + tw]))
            tile_means.append(tm)
            tile_coords.append((tx, ty, tw, th, tm))

    ela_candidate_regions = []
    max_tile_mean = mean_residual
    max_tile_z = 0.0
    if len(tile_means) >= 4:
        arr_tm = np.asarray(tile_means, dtype=np.float64)
        med_tm = float(np.median(arr_tm))
        mad_tm = float(np.median(np.abs(arr_tm - med_tm)))
        scale_tm = max(1.4826 * mad_tm, 0.35)
        max_tile_mean = float(np.max(arr_tm))
        for tx, ty, tw, th, tm in tile_coords:
            z = (tm - med_tm) / scale_tm
            if z > max_tile_z:
                max_tile_z = float(z)
            if z >= 4.0 and tm >= max(med_tm * 2.2, med_tm + 1.8):
                ela_candidate_regions.append({
                    "x": tx,
                    "y": ty,
                    "width": tw,
                    "height": th,
                    "score": round(float(z), 4),
                    "tile_mean": round(tm, 4),
                })
        ela_candidate_regions.sort(key=lambda r: r["score"], reverse=True)
        ela_candidate_regions = ela_candidate_regions[:5]

    return {
        "anomaly_score": round(mean_residual, 4),
        "mean_residual": round(mean_residual, 4),
        "max_residual": round(max_residual, 4),
        "nonzero_ratio": round(nonzero_ratio, 4),
        "max_tile_mean": round(max_tile_mean, 4),
        "max_tile_z": round(max_tile_z, 4),
        "ela_candidate_regions": ela_candidate_regions,
        "ela_map": ela_map,
        "quality": used_quality,
        "ela_image_base64": ela_image_base64,
        "visualization_width": visualization_width,
        "visualization_height": visualization_height,
    }


# TRACE: Analyze jpeg ghost — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_jpeg_ghost(
    image_path: str,
    qualities=(60, 70, 80, 90),
    block_size: int = JPEG_GHOST_BLOCK_SIZE,
) -> dict:
    """JPEG ghost analysis: minimum-difference quality per block (CPU-only).

    The image is re-compressed in memory at each quality in `qualities`
    (clamped to [1, 100]). For every `block_size` x `block_size` block
    (64x64 by default; partial edge blocks are included), the mean absolute
    pixel difference between the original block and each re-compressed
    version is computed, and the quality minimizing that difference is
    reported as the block's "ghost" quality.

    Blocks re-compressed at a lower quality than the image's original
    quality tend to have their minimum at the original quality; regions
    pasted in at a different quality show a different per-block
    minimum-difference quality. Findings are experimental, not proof of
    manipulation.
    """

    # Normalize requested qualities: unique ints in [1, 100], ascending.
    normalized_qualities = sorted({max(1, min(100, int(q))) for q in qualities})
    if not normalized_qualities:
        raise ValueError("qualities must contain at least one quality value")
    if int(block_size) < 1:
        raise ValueError("block_size must be >= 1")
    block = int(block_size)

    # Load and normalize the image (never modifies the original file)
    original = Image.open(image_path).convert("RGB")
    original_array = np.asarray(original, dtype=np.float32)
    height, width = original_array.shape[:2]

    # Re-compress in memory once per quality
    recompressed_arrays = []
    for quality in normalized_qualities:
        buffer = io.BytesIO()
        original.save(buffer, format="JPEG", quality=quality)
        buffer.seek(0)
        recompressed_arrays.append(
            np.asarray(Image.open(buffer).convert("RGB"), dtype=np.float32)
        )

    blocks = []
    quality_histogram = {str(q): 0 for q in normalized_qualities}
    quality_grid = []
    min_differences = []

    for y in range(0, height, block):
        grid_row = []
        for x in range(0, width, block):
            tw = min(block, width - x)
            th = min(block, height - y)
            original_block = original_array[y:y + th, x:x + tw]

            per_quality_diffs = {}
            best_quality = normalized_qualities[0]
            best_difference = float("inf")
            for quality, recompressed in zip(normalized_qualities, recompressed_arrays):
                diff = float(np.mean(np.abs(original_block - recompressed[y:y + th, x:x + tw])))
                per_quality_diffs[str(quality)] = round(diff, 4)
                if diff < best_difference:
                    best_difference = diff
                    best_quality = quality

            quality_histogram[str(best_quality)] += 1
            grid_row.append(best_quality)
            min_differences.append(best_difference)
            blocks.append({
                "x": int(x),
                "y": int(y),
                "w": int(tw),
                "h": int(th),
                # quality minimizing mean absolute difference for this block
                "best_quality": int(best_quality),
                "minimum_difference_quality": int(best_quality),
                "min_difference_quality": int(best_quality),
                "quality": int(best_quality),
                "min_difference": round(best_difference, 4),
                "differences": per_quality_diffs,
            })
        quality_grid.append(grid_row)

    # Most common per-block minimum-difference quality
    dominant_quality = None
    if quality_histogram:
        dominant_quality = int(max(
            normalized_qualities,
            key=lambda q: (quality_histogram[str(q)], q),
        ))

    return {
        "method": "jpeg_ghost_min_difference_quality",
        "qualities": list(normalized_qualities),
        "block_size": block,
        "image_width": int(width),
        "image_height": int(height),
        "block_count": len(blocks),
        "blocks": blocks,
        # Flat list of per-block minimum-difference quality (row-major)
        "block_qualities": [b["best_quality"] for b in blocks],
        # 2D grid of per-block minimum-difference quality
        "quality_grid": quality_grid,
        "quality_histogram": quality_histogram,
        "dominant_quality": dominant_quality,
        "mean_min_difference": round(float(np.mean(min_differences)), 4) if min_differences else 0.0,
        "note": (
            "Experimental JPEG ghost analysis. Per-block minimum-difference "
            "quality can indicate regions re-compressed at a different quality "
            "(e.g. spliced content); it is not proof of manipulation."
        ),
    }
