import cv2
import numpy as np


def calculate_entropy(image: np.ndarray) -> float:
    """
    Calculate Shannon entropy from the grayscale
    intensity distribution of an image.
    """

    # Convert image to grayscale if needed
    if len(image.shape) == 3:
        gray = cv2.cvtColor(image, cv2.COLOR_BGR2GRAY)
    else:
        gray = image

    # Count how often each pixel intensity occurs
    histogram = cv2.calcHist(
        [gray],
        [0],
        None,
        [256],
        [0, 256]
    ).flatten()

    total = float(histogram.sum())

    # No pixels / unsupported dtype produced an empty histogram
    if total <= 0 or not np.isfinite(total):
        return 0.0

    # Convert counts into probabilities
    probabilities = histogram / total

    # Remove zero probabilities to avoid log2(0)
    probabilities = probabilities[
        probabilities > 0
    ]

    # Shannon entropy
    entropy = -np.sum(
        probabilities * np.log2(probabilities)
    )

    result = float(entropy)
    return result if np.isfinite(result) else 0.0


def calculate_edge_density(image: np.ndarray) -> float:
    """
    Calculate the proportion of pixels detected as edges.
    """

    if len(image.shape) == 3:
        gray = cv2.cvtColor(
            image,
            cv2.COLOR_BGR2GRAY
        )
    else:
        gray = image

    edges = cv2.Canny(
        gray,
        100,
        200
    )

    edge_pixels = np.count_nonzero(edges)
    total_pixels = edges.size

    edge_density = edge_pixels / total_pixels

    return float(edge_density)


def analyze_entropy(image: np.ndarray) -> dict:
    """
    Run entropy and edge-density analysis.
    """

    entropy = calculate_entropy(image)

    edge_density = calculate_edge_density(image)

    structured_region = (
        0.05 < edge_density < 0.35
    )

    return {
        "entropy": round(entropy, 4),
        "edge_density": round(edge_density, 4),
        "structured_region": structured_region
    }