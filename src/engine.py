# MODULE LOG: src/engine.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import cv2

from src.config import (
    APP_VERSION,
    ELA_QUALITY,
    MAX_IMAGE_PIXELS,
    MAX_PDF_PAGES,
)
from src.processors.ela import analyze_ela
from src.processors.entropy import analyze_entropy
from src.processors.evidence import build_evidence_summary
from src.processors.heatmap import draw_top_regions
from src.processors.image_forensics import (
    _encode_bgr_png_data_uri,
    analyze_copy_move,
    analyze_frequency_and_channels,
    analyze_noise_residual,
    analyze_pca,
)
from src.processors.jpeg_forensics import analyze_jpeg_compression
from src.processors.localization import analyze_jpeg_compression as analyze_dct_localization
from src.processors.metadata import (
    compute_sha256,
    extract_image_metadata,
    extract_pdf_metadata,
)
from src.processors.pdf import analyze_pdf
from src.processors.pdf_forensics import analyze_pdf_forensics
from src.processors.spatial import analyze_spatial


logger = logging.getLogger(__name__)


SUPPORTED_IMAGE_FORMATS = {"jpg", "jpeg", "png", "bmp", "tif", "tiff", "webp"}
SUPPORTED_DOCUMENT_FORMATS = {"pdf"}
SUPPORTED_VIDEO_FORMATS = {"mp4", "avi", "mov", "mkv"}

JPEG_EXTENSIONS = {"jpg", "jpeg"}
NON_JPEG_IMAGE_EXTENSIONS = {"png", "bmp", "tif", "tiff", "webp"}

PROCESSOR_NAMES = (
    "metadata",
    "entropy",
    "spatial",
    "ela",
    "jpeg_compression",
    "dct_localization",
    "noise_residual",
    "copy_move",
    "frequency_analysis",
    "pca_analysis",
    "pdf",
    "pdf_forensics",
)

ELA_PUBLIC_KEYS = (
    "anomaly_score",
    "mean_residual",
    "max_residual",
    "nonzero_ratio",
    "max_tile_mean",
    "max_tile_z",
    "ela_candidate_regions",
    "quality",
    "ela_image_base64",
    "visualization_width",
    "visualization_height",
)


# TRACE: Internal helper: run processor — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _run_processor(processor_status, name, fn, *args, **kwargs):
    """Internal helper: run processor. Logs entry, exit, duration, and errors."""
    start = time.perf_counter()
    try:
        result = fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001
        duration_ms = (time.perf_counter() - start) * 1000.0
        processor_status[name] = {
            "status": "failed",
            "duration_ms": round(duration_ms, 3),
            "error": str(exc),
        }
        # Processor isolation: log + continue; never modify original evidence.
        logger.warning("processor %s failed (%.1f ms): %s", name, duration_ms, exc)
        return None
    duration_ms = (time.perf_counter() - start) * 1000.0
    processor_status[name] = {
        "status": "succeeded",
        "duration_ms": round(duration_ms, 3),
        "error": None,
    }
    logger.info("processor %s succeeded (%.1f ms)", name, duration_ms)
    return result


# TRACE: Internal helper: skipped — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _skipped():
    """Internal helper: skipped. Logs entry, exit, duration, and errors."""
    return {"status": "skipped", "duration_ms": 0.0, "error": None}


# TRACE: Internal helper: attach calibrated indicator — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _attach_calibrated_indicator(
    evidence_result: dict,
    ela_result: dict | None,
    noise_result: dict | None,
    copymove_result: dict | None,
    dct_result: dict | None,
    metadata_result: dict | None = None,
) -> None:
    """Attach optional calibrated fusion indicator and triage summary."""
    from src.processors.evidence import build_triage_summary

    cfg_path = Path(__file__).resolve().parent.parent / "eval" / "calibrated_config.json"
    if cfg_path.exists():
        try:
            import json
            import math

            cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            feats = {
                "ela_max_tile_z": float((ela_result or {}).get("max_tile_z") or 0.0),
                "noise_outlier_count": float((noise_result or {}).get("outlier_tile_count") or 0.0),
                "copymove_clusters": float((copymove_result or {}).get("cluster_count") or 0.0),
                "dct_candidate_count": float(len((dct_result or {}).get("candidate_regions") or [])),
            }
            norm = cfg["normalization"]
            weights = cfg["weights"]
            z = float(cfg["bias"])
            for idx, name in enumerate(cfg["features"]):
                mean = float(norm["mean"][idx])
                scale = float(norm["scale"][idx]) or 1.0
                z += float(weights[idx]) * ((feats.get(name, 0.0) - mean) / scale)
            if cfg.get("method") == "logistic":
                z = max(-30.0, min(30.0, z))
                score = 1.0 / (1.0 + math.exp(-z))
            else:
                score = z
            thr = float(cfg.get("decision_threshold", 0.5))
            indicators = evidence_result.setdefault("experimental_indicators", {})
            indicators["calibrated_fusion"] = {
                "score": round(score, 4),
                "threshold": round(thr, 4),
                "above_threshold": bool(score >= thr),
                "method": cfg.get("fusion", cfg.get("method", "unknown")),
                "note": "Experimental calibrated fusion score; does not prove forgery or authenticity.",
            }
        except Exception as exc:  # noqa: BLE001
            logger.debug("Skipping calibrated_fusion indicator: %s", exc)

    evidence_result["triage_summary"] = build_triage_summary(
        metadata_result,
        evidence_result,
        ela=ela_result,
        noise_residual=noise_result,
        copy_move=copymove_result,
        dct=dct_result,
    )


# TRACE: Internal helper: mark skipped — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _mark_skipped(processor_status, name):
    """Internal helper: mark skipped. Logs entry, exit, duration, and errors."""
    skipped = _skipped()
    processor_status[name] = skipped
    logger.info(
        "processor %s skipped (%.1f ms)", name, skipped["duration_ms"]
    )


# TRACE: Internal helper: processor error — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _processor_error(processor_status, name):
    """Internal helper: processor error. Logs entry, exit, duration, and errors."""
    status = processor_status.get(name) or {}
    return str(status.get("error") or "processor failed")


# TRACE: Internal helper: clean ela — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _clean_ela(ela_result, processor_status):
    """Internal helper: clean ela. Logs entry, exit, duration, and errors."""
    if ela_result is None:
        return {"error": _processor_error(processor_status, "ela")}
    return {key: ela_result.get(key) for key in ELA_PUBLIC_KEYS}


# TRACE: Internal helper: clean metadata — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _clean_metadata(metadata_result, processor_status, name):
    """Internal helper: clean metadata. Logs entry, exit, duration, and errors."""
    if metadata_result is None:
        return {"error": _processor_error(processor_status, name)}
    return {key: value for key, value in metadata_result.items() if key != "image_info"}


# TRACE: Internal helper: fallback image info — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _fallback_image_info(image):
    """Internal helper: fallback image info. Logs entry, exit, duration, and errors."""
    height, width = image.shape[:2]
    return {"width": int(width), "height": int(height)}


# TRACE: Internal helper: run dct with overlay — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _run_dct_with_overlay(image_path: str, image_bgr):
    """Internal helper: run dct with overlay. Logs entry, exit, duration, and errors."""
    dct_result = analyze_dct_localization(image_path)
    regions = dct_result.get("candidate_regions") or []
    mapped_regions = [
        {**r, "overall_deviation": r.get("overall_deviation", r.get("score", 0.0))}
        for r in regions
    ]
    overlay = draw_top_regions(image_bgr, mapped_regions)
    overlay_uri, viz_w, viz_h = _encode_bgr_png_data_uri(overlay, max_dim=1200)
    dct_result["overlay_image_base64"] = overlay_uri
    dct_result["visualization_width"] = viz_w
    dct_result["visualization_height"] = viz_h
    dct_result["validated"] = False
    return dct_result


# TRACE: Analyze file — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_file(file_path, *, ela_quality=None, original_filename=None):
    """Analyze file. Logs entry, exit, duration, and errors."""
    path = Path(file_path)
    if not path.exists() or not path.is_file():
        raise FileNotFoundError(f"File not found: {file_path}")

    extension = path.suffix.lower().lstrip(".")
    sha256 = compute_sha256(str(path))
    size_bytes = path.stat().st_size
    logger.info("analyze_file start; format=%s size_bytes=%s", extension or "unknown", size_bytes)
    used_ela_quality = (
        ELA_QUALITY if ela_quality is None else max(1, min(100, int(ela_quality)))
    )

    processor_status = {name: _skipped() for name in PROCESSOR_NAMES}
    original_name = original_filename or path.name

    # TRACE: Examination record — entry, exit, duration, and errors are logged.
    @log_call(LOG)
    def examination_record(format_string):
        """Examination record. Logs entry, exit, duration, and errors."""
        return {
            "examination_id": str(uuid.uuid4()),
            "timestamp_utc": datetime.now(timezone.utc).isoformat(),
            "software_version": APP_VERSION,
            "original_filename": original_name,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "detected_format": format_string,
            "parameters": {
                "ela_quality": used_ela_quality,
                "max_pdf_pages": MAX_PDF_PAGES,
                "max_image_pixels": MAX_IMAGE_PIXELS,
            },
            "processor_status": processor_status,
        }

    # JPEG PIPELINE
    if extension in JPEG_EXTENSIONS:
        image = cv2.imread(str(path))
        if image is None:
            logger.error("Unable to decode JPEG image")
            raise ValueError("Unable to decode JPEG image")

        metadata_result = _run_processor(
            processor_status, "metadata", extract_image_metadata, str(path)
        )
        entropy_result = _run_processor(
            processor_status, "entropy", analyze_entropy, image
        )
        spatial_result = _run_processor(
            processor_status, "spatial", analyze_spatial, image
        )
        ela_result = _run_processor(
            processor_status, "ela", analyze_ela, str(path), quality=used_ela_quality
        )
        jpeg_result = _run_processor(
            processor_status, "jpeg_compression", analyze_jpeg_compression, str(path)
        )
        dct_result = _run_processor(
            processor_status, "dct_localization", _run_dct_with_overlay, str(path), image
        )
        noise_result = _run_processor(
            processor_status, "noise_residual", analyze_noise_residual, image
        )
        copymove_result = _run_processor(
            processor_status, "copy_move", analyze_copy_move, image
        )
        freq_result = _run_processor(
            processor_status, "frequency_analysis", analyze_frequency_and_channels, image
        )
        pca_result = _run_processor(
            processor_status, "pca_analysis", analyze_pca, image
        )
        _mark_skipped(processor_status, "pdf")
        _mark_skipped(processor_status, "pdf_forensics")

        if metadata_result is not None and isinstance(
            metadata_result.get("image_info"), dict
        ):
            image_info = dict(metadata_result["image_info"])
        else:
            image_info = _fallback_image_info(image)

        try:
            evidence_result = build_evidence_summary(
                ela=ela_result, entropy=entropy_result, spatial=spatial_result
            )
        except Exception:  # noqa: BLE001
            evidence_result = {
                "assessment": "NOT_DETERMINED",
                "descriptive_measurements": {},
                "experimental_indicators": {},
                "limitations": [],
            }
        _attach_calibrated_indicator(
            evidence_result, ela_result, noise_result, copymove_result, dct_result, metadata_result
        )

        result = {
            "file_type": "image",
            "format": "JPEG",
            "image_info": image_info,
            "analysis": {
                "image_info": image_info,
                "metadata": _clean_metadata(
                    metadata_result, processor_status, "metadata"
                ),
                "entropy": (
                    entropy_result
                    if entropy_result is not None
                    else {"error": _processor_error(processor_status, "entropy")}
                ),
                "ela": _clean_ela(ela_result, processor_status),
                "spatial": (
                    spatial_result
                    if spatial_result is not None
                    else {"error": _processor_error(processor_status, "spatial")}
                ),
                "jpeg_compression": (
                    jpeg_result
                    if jpeg_result is not None
                    else {"error": _processor_error(processor_status, "jpeg_compression")}
                ),
                "dct_localization": (
                    dct_result
                    if dct_result is not None
                    else {"error": _processor_error(processor_status, "dct_localization")}
                ),
                "noise_residual": (
                    noise_result
                    if noise_result is not None
                    else {"error": _processor_error(processor_status, "noise_residual")}
                ),
                "copy_move": (
                    copymove_result
                    if copymove_result is not None
                    else {"error": _processor_error(processor_status, "copy_move")}
                ),
                "frequency_analysis": (
                    freq_result
                    if freq_result is not None
                    else {"error": _processor_error(processor_status, "frequency_analysis")}
                ),
                "pca_analysis": (
                    pca_result
                    if pca_result is not None
                    else {"error": _processor_error(processor_status, "pca_analysis")}
                ),
                "evidence": evidence_result,
            },
            "status": "analysis_complete",
            "limitations": [
                "Entropy, edge density and spatial variance are descriptive measurements.",
                "ELA differences do not prove manipulation.",
                "JPEG compression, DCT alignment, noise residual, and copy-move signals are experimental and do not prove forgery.",
                "The analysis requires validation on representative authentic and edited images.",
            ],
        }
        result["examination_record"] = examination_record("JPEG")
        return result

    # NON-JPEG IMAGE PIPELINE
    elif extension in NON_JPEG_IMAGE_EXTENSIONS:
        image = cv2.imread(str(path))
        if image is None:
            logger.error("Unable to decode image; format=%s", extension or "unknown")
            raise ValueError("Unable to decode image")

        metadata_result = _run_processor(
            processor_status, "metadata", extract_image_metadata, str(path)
        )
        entropy_result = _run_processor(
            processor_status, "entropy", analyze_entropy, image
        )
        spatial_result = _run_processor(
            processor_status, "spatial", analyze_spatial, image
        )
        noise_result = _run_processor(
            processor_status, "noise_residual", analyze_noise_residual, image
        )
        copymove_result = _run_processor(
            processor_status, "copy_move", analyze_copy_move, image
        )
        freq_result = _run_processor(
            processor_status, "frequency_analysis", analyze_frequency_and_channels, image
        )
        pca_result = _run_processor(
            processor_status, "pca_analysis", analyze_pca, image
        )
        _mark_skipped(processor_status, "ela")
        _mark_skipped(processor_status, "jpeg_compression")
        _mark_skipped(processor_status, "dct_localization")
        _mark_skipped(processor_status, "pdf")
        _mark_skipped(processor_status, "pdf_forensics")

        if metadata_result is not None and isinstance(
            metadata_result.get("image_info"), dict
        ):
            image_info = dict(metadata_result["image_info"])
        else:
            image_info = _fallback_image_info(image)

        try:
            evidence_result = build_evidence_summary(
                entropy=entropy_result, spatial=spatial_result
            )
        except Exception:  # noqa: BLE001
            evidence_result = {
                "assessment": "NOT_DETERMINED",
                "descriptive_measurements": {},
                "experimental_indicators": {},
                "limitations": [],
            }
        _attach_calibrated_indicator(
            evidence_result, None, noise_result, copymove_result, None, metadata_result
        )

        format_string = extension.upper()
        result = {
            "file_type": "image",
            "format": format_string,
            "image_info": image_info,
            "analysis": {
                "image_info": image_info,
                "metadata": _clean_metadata(
                    metadata_result, processor_status, "metadata"
                ),
                "entropy": (
                    entropy_result
                    if entropy_result is not None
                    else {"error": _processor_error(processor_status, "entropy")}
                ),
                "spatial": (
                    spatial_result
                    if spatial_result is not None
                    else {"error": _processor_error(processor_status, "spatial")}
                ),
                "noise_residual": (
                    noise_result
                    if noise_result is not None
                    else {"error": _processor_error(processor_status, "noise_residual")}
                ),
                "copy_move": (
                    copymove_result
                    if copymove_result is not None
                    else {"error": _processor_error(processor_status, "copy_move")}
                ),
                "frequency_analysis": (
                    freq_result
                    if freq_result is not None
                    else {"error": _processor_error(processor_status, "frequency_analysis")}
                ),
                "pca_analysis": (
                    pca_result
                    if pca_result is not None
                    else {"error": _processor_error(processor_status, "pca_analysis")}
                ),
                "evidence": evidence_result,
            },
            "status": "analysis_complete",
            "limitations": [
                "These measurements are not standalone manipulation detectors.",
                "JPEG-specific analysis was not applied.",
                "Noise residual and copy-move signals are experimental and require validation against representative test data.",
            ],
        }
        result["examination_record"] = examination_record(format_string)
        return result

    # PDF PIPELINE
    elif extension == "pdf":
        pdf_result = _run_processor(processor_status, "pdf", analyze_pdf, str(path))
        pdf_metadata_result = _run_processor(
            processor_status, "metadata", extract_pdf_metadata, str(path)
        )
        pdf_forensics_result = _run_processor(
            processor_status, "pdf_forensics", analyze_pdf_forensics, str(path)
        )
        for skipped_name in (
            "entropy",
            "spatial",
            "ela",
            "jpeg_compression",
            "dct_localization",
            "noise_residual",
            "copy_move",
            "frequency_analysis",
            "pca_analysis",
        ):
            _mark_skipped(processor_status, skipped_name)

        pdf_data = pdf_result if pdf_result is not None else {}
        document_consistency = pdf_data.get("document_consistency")
        try:
            evidence_result = build_evidence_summary(
                document_consistency=document_consistency
            )
        except Exception:  # noqa: BLE001
            evidence_result = {
                "assessment": "NOT_DETERMINED",
                "descriptive_measurements": {},
                "experimental_indicators": {},
                "limitations": [],
            }

        result = {
            "file_type": "document",
            "format": "PDF",
            "analysis": {
                **pdf_data,
                "metadata": _clean_metadata(
                    pdf_metadata_result, processor_status, "metadata"
                ),
                "pdf_forensics": (
                    pdf_forensics_result
                    if pdf_forensics_result is not None
                    else {"error": _processor_error(processor_status, "pdf_forensics")}
                ),
                "evidence": evidence_result,
            },
            "status": "analysis_complete",
            "limitations": [
                "Page-level statistical differences can reflect legitimate page layout differences.",
                "Document consistency, revision, font, and embedded-image findings are experimental leads and require validation.",
            ],
        }
        result["examination_record"] = examination_record("PDF")
        return result

    # VIDEO PIPELINE
    elif extension in SUPPORTED_VIDEO_FORMATS:
        format_string = extension.upper()
        result = {
            "file_type": "video",
            "format": format_string,
            "status": "pipeline_pending",
            "message": "Video analysis is not implemented yet.",
        }
        result["examination_record"] = examination_record(format_string)
        return result

    # UNKNOWN / UNSUPPORTED
    format_string = extension or "unknown"
    result = {"file_type": "unknown", "format": format_string, "status": "unsupported"}
    result["examination_record"] = examination_record(format_string)
    return result
