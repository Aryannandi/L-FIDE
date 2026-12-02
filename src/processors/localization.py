# MODULE LOG: src/processors/localization.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)

from pathlib import Path

import cv2
import numpy as np
from PIL import Image


JPEG_BLOCK_SIZE = 8


# TRACE: Internal helper: get luminance quantization table — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _get_luminance_quantization_table(
    image: Image.Image,
) -> np.ndarray:
    """
    Extract the JPEG luminance quantization table.

    Pillow stores JPEG quantization tables as a mapping
    from table index to 64 quantization values.
    """

    if not image.quantization:
        raise ValueError(
            "JPEG quantization table is unavailable"
        )

    # Table 0 is normally the luminance table.
    table = image.quantization.get(0)

    if table is None:
        # Fall back to the first available table.
        table = next(
            iter(image.quantization.values())
        )

    if len(table) != 64:
        raise ValueError(
            "Unexpected JPEG quantization table size"
        )

    return np.asarray(
        table,
        dtype=np.float32,
    ).reshape(8, 8)


# TRACE: Internal helper: calculate dct block — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _calculate_dct_block(
    gray: np.ndarray,
    x: int,
    y: int,
) -> np.ndarray:
    """
    Calculate the 8x8 DCT coefficients for one block.
    """

    block = gray[
        y:y + JPEG_BLOCK_SIZE,
        x:x + JPEG_BLOCK_SIZE,
    ]

    if block.shape != (
        JPEG_BLOCK_SIZE,
        JPEG_BLOCK_SIZE,
    ):
        return None

    block = block.astype(
        np.float32
    )

    # JPEG operates on approximately
    # centered pixel values.
    block -= 128.0

    return cv2.dct(block)


# TRACE: Internal helper: calculate block alignment — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _calculate_block_alignment(
    coefficients: np.ndarray,
    quantization: np.ndarray,
) -> float:
    """
    Estimate how closely decoded DCT coefficients align
    with the JPEG luminance quantization steps.

    This is an experimental compression-consistency
    measurement. It is NOT a manipulation detector.
    """

    # Ignore the DC coefficient because it is strongly
    # affected by overall block brightness.
    ac_coefficients = coefficients.copy()
    ac_coefficients[0, 0] = 0.0

    quantization = np.maximum(
        quantization,
        1.0,
    )

    normalized = (
        ac_coefficients / quantization
    )

    distance_from_integer = np.abs(
        normalized
        - np.round(normalized)
    )

    # Smaller distance means stronger alignment.
    alignment = 1.0 - float(
        np.mean(distance_from_integer)
    )

    return float(
        np.clip(
            alignment,
            0.0,
            1.0,
        )
    )


# TRACE: Internal helper: robust normalize — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _robust_normalize(
    values: np.ndarray,
) -> np.ndarray:
    """
    Normalize values using percentile limits.
    """

    if values.size == 0:
        return values

    low = float(
        np.percentile(
            values,
            5,
        )
    )

    high = float(
        np.percentile(
            values,
            95,
        )
    )

    if high <= low:
        return np.zeros_like(
            values,
            dtype=np.float32,
        )

    normalized = (
        values - low
    ) / (
        high - low
    )

    return np.clip(
        normalized,
        0.0,
        1.0,
    ).astype(np.float32)


# TRACE: Analyze jpeg compression — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_jpeg_compression(
    image_path: str,
    max_regions: int = 5,
) -> dict:
    """
    Analyze JPEG compression characteristics.

    The analysis uses:
    - JPEG quantization tables
    - 8x8 DCT blocks
    - local block-level compression measurements

    The output identifies compression characteristics that
    may deserve further examination.

    It does NOT determine whether an image is forged.
    """

    path = Path(image_path)

    if not path.exists():
        raise FileNotFoundError(
            f"JPEG file not found: {image_path}"
        )

    with Image.open(path) as image:
        if image.format != "JPEG":
            raise ValueError(
                "JPEG forensic analysis requires a JPEG file"
            )

        quantization = (
            _get_luminance_quantization_table(
                image
            )
        )

        # -----------------------------------------------------
        # Decode image
        # -----------------------------------------------------

        image_array = np.asarray(
            image.convert("RGB")
        )

    # ---------------------------------------------------------
    # Decode image
    # ---------------------------------------------------------

    gray = cv2.cvtColor(
        image_array,
        cv2.COLOR_RGB2GRAY,
    )

    height, width = gray.shape

    # Only complete JPEG blocks.
    usable_width = (
        width // JPEG_BLOCK_SIZE
    ) * JPEG_BLOCK_SIZE

    usable_height = (
        height // JPEG_BLOCK_SIZE
    ) * JPEG_BLOCK_SIZE

    gray = gray[
        :usable_height,
        :usable_width,
    ]

    # ---------------------------------------------------------
    # Analyze 8x8 blocks (vectorized 2D DCT-II across all blocks)
    # ---------------------------------------------------------

    rows = usable_height // JPEG_BLOCK_SIZE
    cols = usable_width // JPEG_BLOCK_SIZE
    total_blocks = rows * cols

    if total_blocks == 0:
        return {
            "method": "jpeg_quantization_dct_analysis",
            "image_width": width,
            "image_height": height,
            "block_count": 0,
            "candidate_region_count": 0,
            "candidate_regions": [],
            "quantization_table": (
                quantization.astype(int).tolist()
            ),
            "note": (
                "No complete JPEG blocks were available "
                "for analysis."
            ),
        }

    # Build orthonormal 8x8 DCT-II transform matrix matching cv2.dct
    k = np.arange(JPEG_BLOCK_SIZE, dtype=np.float32)[:, None]
    n = np.arange(JPEG_BLOCK_SIZE, dtype=np.float32)[None, :]
    dct_mat = np.cos(np.pi * (2.0 * n + 1.0) * k / (2.0 * JPEG_BLOCK_SIZE))
    dct_mat[0, :] *= np.sqrt(1.0 / JPEG_BLOCK_SIZE)
    dct_mat[1:, :] *= np.sqrt(2.0 / JPEG_BLOCK_SIZE)

    blocks = (
        gray.reshape(rows, JPEG_BLOCK_SIZE, cols, JPEG_BLOCK_SIZE)
        .transpose(0, 2, 1, 3)
        .astype(np.float32)
        - 128.0
    )
    coeffs = np.einsum("ij,rcjk,lk->rcil", dct_mat, blocks, dct_mat)
    coeffs[:, :, 0, 0] = 0.0

    # Filter out flat/uniform blocks (near-zero AC energy) that bias alignment
    ac_energy_grid = np.mean(np.abs(coeffs), axis=(2, 3))
    active_mask = ac_energy_grid >= 1.5

    safe_q = np.maximum(quantization, 1.0)
    normalized = coeffs / safe_q
    dist = np.abs(normalized - np.round(normalized))
    alignment_grid = np.clip(1.0 - np.mean(dist, axis=(2, 3)), 0.0, 1.0)

    active_alignments = (
        alignment_grid[active_mask] if np.any(active_mask) else alignment_grid.reshape(-1)
    ).astype(np.float32)

    # ---------------------------------------------------------
    # Build alignment distribution
    # ---------------------------------------------------------

    median_alignment = float(
        np.median(
            active_alignments
        )
    )

    absolute_deviation = np.abs(
        active_alignments
        - median_alignment
    )

    deviation_scale = float(
        np.percentile(
            absolute_deviation,
            75,
        )
    )

    # Floor scale so minor rounding noise in uniformly compressed authentic
    # JPEGs does not inflate deviation scores into false positives.
    deviation_scale = max(deviation_scale, 0.025)

    deviation_scores = (
        np.abs(alignment_grid - median_alignment)
        / deviation_scale
    )

    # ---------------------------------------------------------
    # Select unusual blocks
    # ---------------------------------------------------------

    candidate_blocks = []
    sel_rows, sel_cols = np.where((deviation_scores >= 3.0) & active_mask)
    for r_idx, c_idx in zip(sel_rows.tolist(), sel_cols.tolist()):
        score = float(deviation_scores[r_idx, c_idx])
        align_val = float(alignment_grid[r_idx, c_idx])
        candidate_blocks.append({
            "x": c_idx * JPEG_BLOCK_SIZE,
            "y": r_idx * JPEG_BLOCK_SIZE,
            "width": JPEG_BLOCK_SIZE,
            "height": JPEG_BLOCK_SIZE,
            "compression_alignment": round(align_val, 5),
            "deviation": round(score, 4),
        })

    # ---------------------------------------------------------
    # Group nearby candidate blocks
    # ---------------------------------------------------------

    candidate_mask = np.zeros(
        (
            usable_height,
            usable_width,
        ),
        dtype=np.uint8,
    )

    for block in candidate_blocks:

        x = block["x"]
        y = block["y"]

        candidate_mask[
            y:y + JPEG_BLOCK_SIZE,
            x:x + JPEG_BLOCK_SIZE,
        ] = 255

    if np.any(candidate_mask):

        kernel = np.ones(
            (3, 3),
            dtype=np.uint8,
        )

        candidate_mask = cv2.morphologyEx(
            candidate_mask,
            cv2.MORPH_CLOSE,
            kernel,
        )

        contours, _ = cv2.findContours(
            candidate_mask,
            cv2.RETR_EXTERNAL,
            cv2.CHAIN_APPROX_SIMPLE,
        )

    else:
        contours = []

    # ---------------------------------------------------------
    # Build candidate regions
    # ---------------------------------------------------------

    regions = []

    minimum_area = max(
        JPEG_BLOCK_SIZE * JPEG_BLOCK_SIZE * 4,
        int(
            usable_width
            * usable_height
            * 0.001
        ),
    )

    for contour in contours:

        x, y, w, h = cv2.boundingRect(
            contour
        )

        area = w * h

        if area < minimum_area:
            continue

        region_blocks = [
            block
            for block in candidate_blocks
            if (
                block["x"] < x + w
                and block["x"] + block["width"] > x
                and block["y"] < y + h
                and block["y"] + block["height"] > y
            )
        ]

        if not region_blocks:
            continue

        region_score = float(
            np.mean(
                [
                    block["deviation"]
                    for block in region_blocks
                ]
            )
        )

        regions.append({
            "x": int(x),
            "y": int(y),
            "width": int(w),
            "height": int(h),
            "area": int(area),
            "score": round(
                region_score,
                4,
            ),
            "requires_examination": True,
        })

    regions.sort(
        key=lambda region: region["score"],
        reverse=True,
    )

    regions = regions[
        :max_regions
    ]

    # ---------------------------------------------------------
    # Final result
    # ---------------------------------------------------------

    return {
        "method": "jpeg_quantization_dct_analysis",
        "image_width": width,
        "image_height": height,
        "block_size": JPEG_BLOCK_SIZE,
        "block_count": total_blocks,
        "median_compression_alignment": round(
            median_alignment,
            5,
        ),
        "candidate_region_count": len(
            regions
        ),
        "candidate_regions": regions,
        "quantization_table": (
            quantization.astype(int).tolist()
        ),
        "note": (
            "This is an experimental JPEG compression "
            "consistency analysis. Candidate regions indicate "
            "unusual block-level behaviour and require manual "
            "examination. They are not proof of manipulation."
        ),
    }