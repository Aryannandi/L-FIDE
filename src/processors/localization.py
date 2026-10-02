import cv2
import numpy as np

from src.config import TILE_SIZE


def _robust_score(value: float, values: np.ndarray) -> float:
    """
    Calculate a robust deviation score using
    Median Absolute Deviation (MAD).
    """

    median = float(np.median(values))
    mad = float(np.median(np.abs(values - median)))

    if mad == 0:
        return 0.0

    return abs(value - median) / (1.4826 * mad)


def _calculate_tile_metrics(tile: np.ndarray) -> dict:
    """
    Calculate deterministic forensic metrics for one image tile.
    """

    if len(tile.shape) == 3:
        gray = cv2.cvtColor(tile, cv2.COLOR_BGR2GRAY)
    else:
        gray = tile

    # ---------------------------------------------------------
    # Entropy
    # ---------------------------------------------------------

    histogram = cv2.calcHist(
        [gray],
        [0],
        None,
        [256],
        [0, 256],
    ).flatten()

    probabilities = histogram / histogram.sum()
    probabilities = probabilities[probabilities > 0]

    entropy = float(
        -np.sum(probabilities * np.log2(probabilities))
    )

    # ---------------------------------------------------------
    # Edge Density
    # ---------------------------------------------------------

    edges = cv2.Canny(
        gray,
        100,
        200,
    )

    edge_density = float(
        np.count_nonzero(edges) / edges.size
    )

    # ---------------------------------------------------------
    # Spatial Variance
    # ---------------------------------------------------------

    laplacian = cv2.Laplacian(
        gray,
        cv2.CV_64F,
    )

    spatial_variance = float(
        np.var(laplacian)
    )

    return {
        "entropy": entropy,
        "edge_density": edge_density,
        "spatial_variance": spatial_variance,
    }


def analyze_tiles(
    image: np.ndarray,
    tile_size: int = TILE_SIZE,
    anomaly_threshold: float = 2.5,
) -> dict:
    """
    Analyze an image using fixed-size tiles.

    Each tile is evaluated using:
    - Entropy
    - Edge density
    - Spatial variance

    Tiles are compared against the distribution of
    all tiles using a robust MAD-based deviation score.

    A tile exceeding anomaly_threshold is marked as
    requiring review.

    Note:
    A high deviation is an anomaly indicator, not proof
    of image manipulation.
    """

    height, width = image.shape[:2]

    tiles = []

    # ---------------------------------------------------------
    # 1. Extract Tiles
    # ---------------------------------------------------------

    for y in range(0, height, tile_size):
        for x in range(0, width, tile_size):

            tile = image[
                y:min(y + tile_size, height),
                x:min(x + tile_size, width),
            ]

            if tile.size == 0:
                continue

            metrics = _calculate_tile_metrics(tile)

            tiles.append({
                "x": x,
                "y": y,
                "width": tile.shape[1],
                "height": tile.shape[0],
                **metrics,
            })

    # ---------------------------------------------------------
    # No Tiles
    # ---------------------------------------------------------

    if not tiles:
        return {
            "tile_size": tile_size,
            "image_width": width,
            "image_height": height,
            "total_tiles": 0,
            "all_tiles": [],
            "top_tiles": [],
            "suspicious_tiles": [],
        }

    # ---------------------------------------------------------
    # 2. Build Metric Distributions
    # ---------------------------------------------------------

    entropy_values = np.array(
        [tile["entropy"] for tile in tiles],
        dtype=np.float64,
    )

    edge_values = np.array(
        [tile["edge_density"] for tile in tiles],
        dtype=np.float64,
    )

    spatial_values = np.array(
        [tile["spatial_variance"] for tile in tiles],
        dtype=np.float64,
    )

    # ---------------------------------------------------------
    # 3. Calculate Tile Deviations
    # ---------------------------------------------------------

    suspicious_tiles = []

    for index, tile in enumerate(tiles):

        entropy_score = _robust_score(
            tile["entropy"],
            entropy_values,
        )

        edge_score = _robust_score(
            tile["edge_density"],
            edge_values,
        )

        spatial_score = _robust_score(
            tile["spatial_variance"],
            spatial_values,
        )

        overall_score = float(
            np.mean([
                entropy_score,
                edge_score,
                spatial_score,
            ])
        )

        tile_result = {
            "x": tile["x"],
            "y": tile["y"],
            "width": tile["width"],
            "height": tile["height"],
            "metrics": {
                "entropy": round(
                    tile["entropy"],
                    4,
                ),
                "edge_density": round(
                    tile["edge_density"],
                    4,
                ),
                "spatial_variance": round(
                    tile["spatial_variance"],
                    4,
                ),
            },
            "deviation": {
                "entropy": round(
                    entropy_score,
                    4,
                ),
                "edge_density": round(
                    edge_score,
                    4,
                ),
                "spatial_variance": round(
                    spatial_score,
                    4,
                ),
            },
            "overall_deviation": round(
                overall_score,
                4,
            ),
        }

        # Replace raw tile with complete result
        tiles[index] = tile_result

        # Threshold-based review candidate
        if overall_score >= anomaly_threshold:
            suspicious_tiles.append(tile_result)

    # ---------------------------------------------------------
    # 4. Sort Suspicious Tiles
    # ---------------------------------------------------------

    suspicious_tiles.sort(
        key=lambda item: item["overall_deviation"],
        reverse=True,
    )

    # ---------------------------------------------------------
    # 5. Rank All Tiles
    # ---------------------------------------------------------

    ranked_tiles = sorted(
        tiles,
        key=lambda item: item["overall_deviation"],
        reverse=True,
    )

    # Top 5 regions for inspection.
    # These are NOT automatically considered manipulated.
    top_tiles = ranked_tiles[:5]

    # ---------------------------------------------------------
    # 6. Return Results
    # ---------------------------------------------------------

    return {
        "tile_size": tile_size,
        "image_width": width,
        "image_height": height,
        "total_tiles": len(tiles),
        "all_tiles": tiles,
        "top_tiles": top_tiles,
        "suspicious_tiles": suspicious_tiles,
    }
