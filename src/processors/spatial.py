import cv2
import numpy as np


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