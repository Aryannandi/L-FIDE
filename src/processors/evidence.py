from typing import Any


def _count_triggered_signals(
    signals: dict[str, Any],
) -> int:
    """
    Count evidence signals that explicitly indicate
    a review condition.

    This is not a probability or confidence score.
    """

    triggered = 0

    for signal in signals.values():
        if isinstance(signal, dict):
            if signal.get("requires_review") is True:
                triggered += 1

    return triggered


def build_evidence_summary(
    *,
    ela: dict | None = None,
    entropy: dict | None = None,
    spatial: dict | None = None,
    localization: dict | None = None,
    document_consistency: dict | None = None,
) -> dict:
    """
    Combine forensic indicators into a structured evidence summary.

    Important:
    This function does not determine whether a file is forged.
    It only combines explicitly triggered review indicators.
    """

    signals: dict[str, Any] = {}

    # ---------------------------------------------------------
    # ELA
    # ---------------------------------------------------------

    if ela is not None:
        signals["ela"] = {
            "available": True,
            "anomaly_score": ela.get("anomaly_score"),
            "requires_review": bool(
                ela.get("requires_review", False)
            ),
        }

    # ---------------------------------------------------------
    # Entropy
    # ---------------------------------------------------------

    if entropy is not None:
        signals["entropy"] = {
            "available": True,
            "entropy": entropy.get("entropy"),
            "edge_density": entropy.get("edge_density"),
            "structured_region": entropy.get(
                "structured_region"
            ),
            "requires_review": bool(
                entropy.get("requires_review", False)
            ),
        }

    # ---------------------------------------------------------
    # Spatial
    # ---------------------------------------------------------

    if spatial is not None:
        signals["spatial"] = {
            "available": True,
            "spatial_variance": spatial.get(
                "spatial_variance"
            ),
            "requires_review": bool(
                spatial.get("requires_review", False)
            ),
        }

    # ---------------------------------------------------------
    # Localization
    # ---------------------------------------------------------

    if localization is not None:

        suspicious_tiles = localization.get(
            "suspicious_tiles",
            [],
        )

        top_tiles = localization.get(
            "top_tiles",
            [],
        )

        signals["localization"] = {
            "available": True,
            "total_tiles": localization.get(
                "total_tiles",
                0,
            ),
            "suspicious_tile_count": len(
                suspicious_tiles
            ),
            "top_regions": top_tiles,
            "requires_review": len(
                suspicious_tiles
            ) > 0,
        }

    # ---------------------------------------------------------
    # Document Consistency
    # ---------------------------------------------------------

    if document_consistency is not None:

        review_candidates = document_consistency.get(
            "review_candidates",
            [],
        )

        signals["document_consistency"] = {
            "available": True,
            "review_candidates": review_candidates,
            "requires_review": len(
                review_candidates
            ) > 0,
        }

    # ---------------------------------------------------------
    # Count independent triggers
    # ---------------------------------------------------------

    triggered_signals = _count_triggered_signals(
        signals
    )

    available_signals = len(signals)

    # ---------------------------------------------------------
    # Assessment
    # ---------------------------------------------------------

    if triggered_signals >= 2:
        assessment = "REQUIRES_REVIEW"

    elif triggered_signals == 1:
        assessment = "REVIEW_INDICATED"

    else:
        assessment = "NO_REVIEW_TRIGGERED"

    # ---------------------------------------------------------
    # Evidence strength
    # ---------------------------------------------------------

    if triggered_signals >= 2:
        evidence_strength = "multiple_indicators"

    elif triggered_signals == 1:
        evidence_strength = "single_indicator"

    else:
        evidence_strength = "no_triggered_indicators"

    return {
        "assessment": assessment,
        "evidence_strength": evidence_strength,
        "triggered_signal_count": triggered_signals,
        "available_signal_count": available_signals,
        "signals": signals,
        "limitations": [
            "Statistical deviation is not proof of manipulation.",
            "Review indicators require human examination.",
            "Thresholds require validation against representative data.",
        ],
    }