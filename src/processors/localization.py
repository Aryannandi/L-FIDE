from pathlib import Path

import cv2
import numpy as np
from PIL import Image


JPEG_BLOCK_SIZE = 8


def _load_jpeg(path: str) -> Image.Image:
    """
    Load a JPEG file and verify that it is actually JPEG.

    The file handle is closed on rejection so no ResourceWarning
    is emitted; callers close the returned image after use.
    """

    image = Image.open(path)

    if image.format != "JPEG":
        image.close()
        raise ValueError(
            "JPEG forensic analysis requires a JPEG file"
        )

    return image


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

    image = _load_jpeg(
        str(path)
    )

    try:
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
    finally:
        image.close()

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
    # Analyze 8x8 blocks
    # ---------------------------------------------------------

    block_records = []

    for y in range(
        0,
        usable_height,
        JPEG_BLOCK_SIZE,
    ):
        for x in range(
            0,
            usable_width,
            JPEG_BLOCK_SIZE,
        ):

            coefficients = (
                _calculate_dct_block(
                    gray,
                    x,
                    y,
                )
            )

            if coefficients is None:
                continue

            alignment = (
                _calculate_block_alignment(
                    coefficients,
                    quantization,
                )
            )

            # AC energy gives context for whether the
            # block contains meaningful frequency content.
            ac = coefficients.copy()
            ac[0, 0] = 0.0

            ac_energy = float(
                np.mean(
                    np.abs(ac)
                )
            )

            block_records.append({
                "x": x,
                "y": y,
                "alignment": alignment,
                "ac_energy": ac_energy,
            })

    if not block_records:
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

    # ---------------------------------------------------------
    # Build alignment distribution
    # ---------------------------------------------------------

    alignment_values = np.asarray(
        [
            block["alignment"]
            for block in block_records
        ],
        dtype=np.float32,
    )

    # We are interested in blocks whose compression
    # behaviour differs from the dominant distribution.
    median_alignment = float(
        np.median(
            alignment_values
        )
    )

    absolute_deviation = np.abs(
        alignment_values
        - median_alignment
    )

    deviation_scale = float(
        np.percentile(
            absolute_deviation,
            75,
        )
    )

    if deviation_scale <= 1e-6:
        deviation_scale = 1e-6

    deviation_scores = (
        absolute_deviation
        / deviation_scale
    )

    # ---------------------------------------------------------
    # Select unusual blocks
    # ---------------------------------------------------------

    candidate_blocks = []

    for index, block in enumerate(
        block_records
    ):

        score = float(
            deviation_scores[index]
        )

        block_result = {
            "x": block["x"],
            "y": block["y"],
            "width": JPEG_BLOCK_SIZE,
            "height": JPEG_BLOCK_SIZE,
            "compression_alignment": round(
                block["alignment"],
                5,
            ),
            "deviation": round(
                score,
                4,
            ),
        }

        # Conservative candidate threshold.
        if score >= 2.5:
            candidate_blocks.append(
                block_result
            )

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
        JPEG_BLOCK_SIZE * JPEG_BLOCK_SIZE,
        int(
            usable_width
            * usable_height
            * 0.0001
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
        "block_count": len(
            block_records
        ),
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