# MODULE LOG: src/processors/evidence.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


from typing import Any


# TRACE: Build evidence summary — entry, exit, duration, and errors are logged.
@log_call(LOG)
def build_evidence_summary(
    *,
    ela: dict | None = None,
    entropy: dict | None = None,
    spatial: dict | None = None,
    localization: dict | None = None,
    document_consistency: dict | None = None,
) -> dict:
    """
    Summarize available measurements and experimental indicators.

    This function does not determine whether a file is forged.
    Unvalidated measurements are not automatically promoted
    to manipulation or review findings.
    """

    descriptive_measurements: dict[str, Any] = {}
    experimental_indicators: dict[str, Any] = {}

    # ELA: descriptive compression-history measurement.
    if ela is not None:
        descriptive_measurements["ela"] = {
            "available": True,
            "anomaly_score": ela.get("anomaly_score"),
            "mean_residual": ela.get("mean_residual"),
            "max_residual": ela.get("max_residual"),
            "nonzero_ratio": ela.get("nonzero_ratio"),
            "interpretation": (
                "Compression differences only; not proof "
                "of manipulation."
            ),
        }

    # Entropy and edge density are descriptive measurements.
    if entropy is not None:
        descriptive_measurements["entropy"] = {
            "available": True,
            "entropy": entropy.get("entropy"),
            "edge_density": entropy.get("edge_density"),
            "structured_region": entropy.get(
                "structured_region"
            ),
            "interpretation": (
                "Describes image information and edges; "
                "not a standalone manipulation detector."
            ),
        }

    # Spatial variance is also descriptive.
    if spatial is not None:
        descriptive_measurements["spatial"] = {
            "available": True,
            "spatial_variance": spatial.get(
                "spatial_variance"
            ),
            "interpretation": (
                "Describes local image variation; "
                "not a standalone manipulation detector."
            ),
        }

    # Legacy localization is recorded only as unavailable
    # for validated forensic assessment.
    if localization is not None:
        experimental_indicators["localization"] = {
            "available": True,
            "validated": False,
            "candidate_count": len(
                localization.get("suspicious_tiles", [])
            ),
            "used_for_assessment": False,
            "interpretation": (
                "Experimental localization is not used "
                "to determine the overall assessment."
            ),
        }

    # PDF page consistency is experimental until validated.
    if document_consistency is not None:
        experimental_indicators["document_consistency"] = {
            "available": True,
            "validated": False,
            "review_candidates": document_consistency.get(
                "review_candidates", []
            ),
            "used_for_assessment": False,
            "interpretation": (
                "Page-level statistical differences can arise "
                "from legitimate layout or content differences."
            ),
        }

    # No validated manipulation detector is currently
    # connected to this assessment layer.
    return {
        "assessment": "NOT_DETERMINED",
        "assessment_scope": (
            "Measurements and experimental indicators only"
        ),
        "validated_trigger_count": 0,
        "descriptive_measurements": descriptive_measurements,
        "experimental_indicators": experimental_indicators,
        "limitations": [
            "This pipeline does not establish whether a file "
            "is authentic or manipulated.",
            "ELA, entropy, edge density and spatial variance "
            "are not standalone manipulation detectors.",
            "PDF consistency findings are experimental and "
            "may reflect legitimate page differences.",
            "No validated manipulation-detection threshold "
            "is currently applied.",
            "Human examination and validation against "
            "representative data are required.",
        ],
    }
