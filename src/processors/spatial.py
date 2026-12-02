# MODULE LOG: src/processors/spatial.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)

import cv2
import numpy as np


# TRACE: Analyze spatial — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_spatial(image: np.ndarray) -> dict:
    """
    Analyze spatial variation using the Laplacian operator.
    """

    # Convert to grayscale if the image has color channels
    if len(image.shape) == 3:
        gray = cv2.cvtColor(
            image,
            cv2.COLOR_BGR2GRAY
        )
    else:
        gray = image

    # Calculate the second-order spatial derivative
    laplacian = cv2.Laplacian(
        gray,
        cv2.CV_64F
    )

    # Measure variance of the Laplacian response
    spatial_variance = float(
        np.var(np.asarray(laplacian, dtype=np.float64))
    )

    return {
        "spatial_variance": round(
            spatial_variance,
            4
        )
    }