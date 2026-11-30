import base64
import io

import numpy as np
from PIL import Image, ImageChops, ImageEnhance

from src.config import ELA_QUALITY


ELA_VISUALIZATION_MAX_DIMENSION = 1600


def _lanczos_resampling():
    """Return LANCZOS resampling enum, with fallback for older Pillow."""

    try:
        return Image.Resampling.LANCZOS
    except AttributeError:  # pragma: no cover - defensive for older Pillow
        return Image.LANCZOS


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

    return {
        "anomaly_score": round(mean_residual, 4),
        "mean_residual": round(mean_residual, 4),
        "max_residual": round(max_residual, 4),
        "nonzero_ratio": round(nonzero_ratio, 4),
        "ela_map": ela_map,
        "quality": used_quality,
        "ela_image_base64": ela_image_base64,
        "visualization_width": visualization_width,
        "visualization_height": visualization_height,
    }
