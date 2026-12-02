# MODULE LOG: src/processors/consistency.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)

import numpy as np


metrics = [
    "entropy",
    "edge_density",
    "spatial_variance",
]

# TRACE: Internal helper: mad — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _mad(values: np.ndarray) -> float:
    """
        Compute the Median Absolute Deviation (MAD) of a 1D array.
        """

    median = np.median(values)
    # mad = np.median(np.abs(values - median))

    return float(
        np.median(
            np.abs(values - median)
        )
    )



# TRACE: Internal helper: robust score — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _robust_score(
        value: float,
        values: np.ndarray
) -> float:
    """
     Calculate a robust deviation score using
    the median and MAD.

    Higher values indicate stronger deviation
    from the document's typical page behavior."""

    median = np.median(values)
    mad = _mad(values)

    if mad == 0:
        return 0.0

    return float(abs(value - median) / (1.4826 * mad))

# TRACE: Analyze document consistency — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_document_consistency(
    page_results: list[dict]
) -> dict:
    """
    Compare forensic measurements across pages.

    This identifies relative outliers. It does NOT
    determine whether a document is forged.
    """

    if not page_results:
        return {
            "status": "no_pages"
        }

    metric_values = {}

    for metric in metrics:

        values = []

        for page in page_results:

            if metric == "entropy":
                value = page["entropy"]["entropy"]

            elif metric == "edge_density":
                value = page["entropy"]["edge_density"]

            else:
                value = page["spatial"]["spatial_variance"]

            values.append(float(value))

        metric_values[metric] = np.asarray(
            values,
            dtype=np.float64
        )

    page_scores = []

    for index, page in enumerate(page_results):

        scores = {}

        for metric in metrics:

            values = metric_values[metric]

            if metric == "entropy":
                value = page["entropy"]["entropy"]

            elif metric == "edge_density":
                value = page["entropy"]["edge_density"]

            else:
                value = page["spatial"]["spatial_variance"]

            scores[metric] = round(
                _robust_score(
                    float(value),
                    values
                ),
                4
            )

        # Combine the independent metric deviations.
        overall_score = float(
            np.mean(
                list(scores.values())
            )
        )

        page_scores.append({
            "page": page["page"],
            "metric_scores": scores,
            "overall_deviation": round(
                overall_score,
                4
            )
        })

    # Sort highest deviations first.
    page_scores.sort(
        key=lambda item: item["overall_deviation"],
        reverse=True
    )

    # This is intentionally a REVIEW threshold,
    # not a forgery threshold.
    review_candidates = [
        item["page"]
        for item in page_scores
        if item["overall_deviation"] >= 2.5
    ]

    return {
        "metrics": metrics,
        "page_scores": page_scores,
        "review_candidates": review_candidates
    }