import io

import numpy as np
from PIL import Image, ImageChops, ImageEnhance

from src.config import ELA_QUALITY


def analyze_ela(image_path: str) -> dict:
    """
    Perform Error Level Analysis on a JPEG image.

    Returns residual measurements and an ELA visualization.
    """

    # Load and normalize the image
    original = Image.open(image_path).convert("RGB")

    # Recompress the image in memory
    buffer = io.BytesIO()

    original.save(
        buffer,
        format="JPEG",
        quality=ELA_QUALITY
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

    return {
        "anomaly_score": round(mean_residual, 4),
        "mean_residual": round(mean_residual, 4),
        "max_residual": round(max_residual, 4),
        "nonzero_ratio": round(nonzero_ratio, 4),
        "ela_map": ela_map
    }