# MODULE LOG: src/processors/heatmap.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)

import cv2
import numpy as np


# TRACE: Create deviation map — entry, exit, duration, and errors are logged.
@log_call(LOG)
def create_deviation_map(
    image: np.ndarray,
    tile_results: list[dict],
) -> np.ndarray:
    """
    Create a visual forensic deviation map.

    The visualization represents statistical deviation between
    analyzed tiles. It does not indicate confirmed manipulation.
    """

    height, width = image.shape[:2]

    deviation_map = np.zeros(
        (height, width),
        dtype=np.float32,
    )

    scores = np.array(
        [
            float(tile["overall_deviation"])
            for tile in tile_results
        ],
        dtype=np.float32,
    )

    if scores.size == 0:
        return image.copy()

    # ---------------------------------------------------------
    # Use percentile scaling rather than maximum scaling.
    # This prevents low-level deviations from covering
    # the entire image.
    # ---------------------------------------------------------

    lower = float(np.percentile(scores, 50))
    upper = float(np.percentile(scores, 95))

    if upper <= lower:
        upper = float(np.max(scores))

    if upper <= lower:
        return image.copy()

    for tile in tile_results:

        x = tile["x"]
        y = tile["y"]
        tile_width = tile["width"]
        tile_height = tile["height"]

        score = float(tile["overall_deviation"])

        normalized = (
            (score - lower)
            / (upper - lower)
        )

        normalized = float(
            np.clip(normalized, 0.0, 1.0)
        )

        deviation_map[
            y:y + tile_height,
            x:x + tile_width
        ] = normalized

    # ---------------------------------------------------------
    # Smooth tile boundaries
    # ---------------------------------------------------------

    deviation_map = cv2.GaussianBlur(
        deviation_map,
        (0, 0),
        sigmaX=18,
    )

    # ---------------------------------------------------------
    # Create transparency mask
    #
    # Low deviation = mostly transparent
    # High deviation = stronger visualization
    # ---------------------------------------------------------

    alpha = np.clip(
        (deviation_map - 0.15) / 0.85,
        0.0,
        1.0,
    )

    alpha = (
        alpha * 0.55
    ).astype(np.float32)

    # ---------------------------------------------------------
    # Convert deviation to visualization
    # ---------------------------------------------------------

    normalized_uint8 = (
        deviation_map * 255
    ).astype(np.uint8)

    colored = cv2.applyColorMap(
        normalized_uint8,
        cv2.COLORMAP_JET,
    )

    # ---------------------------------------------------------
    # Blend with original image
    # ---------------------------------------------------------

    image_float = image.astype(
        np.float32
    )

    colored_float = colored.astype(
        np.float32
    )

    alpha_3d = alpha[:, :, np.newaxis]

    result = (
        image_float * (1.0 - alpha_3d)
        + colored_float * alpha_3d
    )

    return np.clip(
        result,
        0,
        255,
    ).astype(np.uint8)


# TRACE: Draw top regions — entry, exit, duration, and errors are logged.
@log_call(LOG)
def draw_top_regions(
    image: np.ndarray,
    top_tiles: list[dict],
) -> np.ndarray:
    """
    Draw bounding boxes around the highest-deviation regions.

    These regions are candidates for further examination,
    not confirmed manipulated regions.
    """

    result = image.copy()

    for rank, tile in enumerate(
        top_tiles,
        start=1,
    ):

        x = tile["x"]
        y = tile["y"]
        width = tile["width"]
        height = tile["height"]

        score = float(
            tile["overall_deviation"]
        )

        # -----------------------------------------------------
        # Bounding box
        # -----------------------------------------------------

        cv2.rectangle(
            result,
            (x, y),
            (x + width, y + height),
            (0, 0, 255),
            2,
        )

        # -----------------------------------------------------
        # Label
        # -----------------------------------------------------

        label = (
            f"Region {rank} | "
            f"Deviation {score:.2f}"
        )

        text_y = max(
            y - 8,
            22,
        )

        # Black background for readability
        text_size, baseline = cv2.getTextSize(
            label,
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            1,
        )

        text_width, text_height = text_size

        cv2.rectangle(
            result,
            (
                x,
                text_y - text_height - baseline - 4,
            ),
            (
                x + text_width + 6,
                text_y + 2,
            ),
            (255, 255, 255),
            -1,
        )

        cv2.putText(
            result,
            label,
            (x + 3, text_y - 2),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (0, 0, 255),
            1,
            cv2.LINE_AA,
        )

    return result