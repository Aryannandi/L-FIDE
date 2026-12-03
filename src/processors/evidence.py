# MODULE LOG: src/processors/evidence.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


from typing import Any


_EDITING_SOFTWARE_MARKERS = (
    "adobe",
    "photoshop",
    "lightroom",
    "illustrator",
    "gimp",
    "canva",
    "snapseed",
    "affinity",
    "pixlr",
    "paint.net",
    "corel",
)


# TRACE: Internal helper: find editing software — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _find_editing_software(metadata: dict | None) -> list[str]:
    """Scan metadata strings for known post-processing/editing software names."""
    if not isinstance(metadata, dict):
        return []
    found: list[str] = []
    text = str(metadata).lower()
    for marker in _EDITING_SOFTWARE_MARKERS:
        if marker in text:
            found.append(marker.title())
    return found


# TRACE: Build triage summary — entry, exit, duration, and errors are logged.
@log_call(LOG)
def build_triage_summary(
    metadata: dict | None,
    evidence: dict,
    *,
    ela: dict | None = None,
    noise_residual: dict | None = None,
    copy_move: dict | None = None,
    dct: dict | None = None,
) -> dict[str, Any]:
    """Build a concise, non-verdict triage summary from all available signals."""
    reasons: list[str] = []
    software = _find_editing_software(metadata)
    if software:
        reasons.append(f"Editing software metadata detected: {', '.join(software)}.")

    fusion = (evidence.get("experimental_indicators") or {}).get("calibrated_fusion")
    fusion_hit = bool(isinstance(fusion, dict) and fusion.get("above_threshold"))
    if fusion_hit:
        reasons.append(
            f"Calibrated fusion score ({fusion.get('score')}) exceeds threshold ({fusion.get('threshold')})."
        )

    ela_z = float((ela or {}).get("max_tile_z") or 0.0)
    if ela_z >= 3.5:
        reasons.append(f"High local ELA residual outlier (max_tile_z={ela_z:.2f}).")

    noise_outliers = int((noise_residual or {}).get("outlier_tile_count") or 0)
    if noise_outliers > 0:
        reasons.append(f"Noise residual detected {noise_outliers} outlier tile(s).")

    cm_clusters = int((copy_move or {}).get("cluster_count") or 0)
    if cm_clusters > 0:
        reasons.append(f"Copy-move analysis found {cm_clusters} geometrically consistent cluster(s).")

    dct_regions = len((dct or {}).get("candidate_regions") or [])
    if dct_regions > 0:
        reasons.append(f"JPEG 8x8 DCT alignment flagged {dct_regions} candidate region(s).")

    if fusion_hit or (cm_clusters > 0 and (ela_z >= 3.5 or noise_outliers > 0)):
        status = "anomalies_detected"
        headline = "Multiple forensic anomalies detected — manual review recommended."
    elif software:
        status = "software_detected"
        headline = "Post-processing/editing software detected in metadata (not proof of forgery)."
    elif reasons:
        status = "minor_indicators"
        headline = "Minor experimental signal(s) noted; no strong manipulation consensus."
    else:
        status = "no_strong_indicators"
        headline = "No strong manipulation indicators detected by automated checks."

    return {
        "status": status,
        "headline": headline,
        "editing_software_detected": software,
        "reasons": reasons,
    }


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
