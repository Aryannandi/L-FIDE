import time
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import cv2

from src.config import (
    APP_VERSION,
    ELA_QUALITY,
    MAX_IMAGE_PIXELS,
    MAX_PDF_PAGES,
)
from src.processors.spatial import analyze_spatial
from src.processors.evidence import build_evidence_summary
from src.processors.ela import analyze_ela
from src.processors.entropy import analyze_entropy
from src.processors.pdf import analyze_pdf
from src.processors.jpeg_forensics import analyze_jpeg_compression
from src.processors.metadata import (
    compute_sha256,
    extract_image_metadata,
    extract_pdf_metadata,
)


SUPPORTED_IMAGE_FORMATS = {
    "jpg", "jpeg", "png", "bmp", "tiff", "webp"
}

SUPPORTED_DOCUMENT_FORMATS = {"pdf"}

SUPPORTED_VIDEO_FORMATS = {
    "mp4", "avi", "mov", "mkv"
}

JPEG_EXTENSIONS = {"jpg", "jpeg"}
NON_JPEG_IMAGE_EXTENSIONS = {"png", "bmp", "tiff", "webp"}

# Keys of the raw ELA result that are JSON-safe and UI-relevant.
# The raw PIL `ela_map` object must NEVER be included in output.
ELA_PUBLIC_KEYS = (
    "anomaly_score",
    "mean_residual",
    "max_residual",
    "nonzero_ratio",
    "quality",
    "ela_image_base64",
    "visualization_width",
    "visualization_height",
)


def _run_processor(
    processor_status: dict,
    name: str,
    fn: Callable,
    *args,
    **kwargs,
) -> Any:
    """
    Run a processor in isolation.

    Times execution in milliseconds. On any Exception, records
    {"status": "failed", "duration_ms": ..., "error": str(exc)}
    in processor_status[name] and returns None instead of
    crashing the whole examination.
    """

    start = time.perf_counter()

    try:
        result = fn(*args, **kwargs)
    except Exception as exc:  # noqa: BLE001 - isolation boundary
        duration_ms = (time.perf_counter() - start) * 1000.0
        processor_status[name] = {
            "status": "failed",
            "duration_ms": round(duration_ms, 3),
            "error": str(exc),
        }
        return None

    duration_ms = (time.perf_counter() - start) * 1000.0
    processor_status[name] = {
        "status": "ok",
        "duration_ms": round(duration_ms, 3),
    }

    return result


def _processor_error(processor_status: dict, name: str) -> str:
    """Return the recorded error string for a failed processor."""

    status = processor_status.get(name) or {}
    return str(status.get("error") or "processor failed")


def _clean_ela(ela_result: dict | None, processor_status: dict) -> dict:
    """Strip the raw PIL ela_map; keep only JSON-safe keys."""

    if ela_result is None:
        return {"error": _processor_error(processor_status, "ela")}

    return {key: ela_result.get(key) for key in ELA_PUBLIC_KEYS}


def _clean_metadata(metadata_result: dict | None, processor_status: dict, name: str) -> dict:
    """Remove redundant image_info; surface isolated failures."""

    if metadata_result is None:
        return {"error": _processor_error(processor_status, name)}

    return {key: value for key, value in metadata_result.items() if key != "image_info"}


def _has_jpeg_signature(path: Path) -> bool:
    """Return True if the file begins with the JPEG SOI marker."""

    try:
        with open(path, "rb") as handle:
            return handle.read(3) == b"\xff\xd8\xff"
    except OSError:
        return False


def _fallback_image_info(image) -> dict:
    """Derive minimal image_info from image.shape when metadata failed."""

    height, width = image.shape[:2]
    return {"width": int(width), "height": int(height)}


def analyze_file(
    file_path: str,
    *,
    ela_quality: int | None = None,
    original_filename: str | None = None,
) -> dict:
    """
    Route a file to its analysis pipeline.

    Measurements and experimental indicators are not
    proof of manipulation.

    `ela_quality` overrides ELA recompression quality (clamped
    to [1, 100]); `original_filename` is recorded in the
    examination record without affecting filesystem access.

    The original file is never modified.
    """

    path = Path(file_path)

    if not path.exists() or not path.is_file():
        raise FileNotFoundError(
            f"File not found: {file_path}"
        )

    extension = path.suffix.lower().lstrip(".")

    # File identity (read-only; never modifies the original file)
    sha256 = compute_sha256(str(path))
    size_bytes = path.stat().st_size

    used_ela_quality = (
        ELA_QUALITY
        if ela_quality is None
        else max(1, min(100, int(ela_quality)))
    )

    processor_status: dict[str, Any] = {}

    original_name = original_filename or path.name

    def examination_record(format_string: str) -> dict:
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
            raise ValueError("Unable to decode JPEG image")

        metadata_result = _run_processor(
            processor_status, "metadata",
            extract_image_metadata, str(path),
        )
        entropy_result = _run_processor(
            processor_status, "entropy",
            analyze_entropy, image,
        )
        spatial_result = _run_processor(
            processor_status, "spatial",
            analyze_spatial, image,
        )
        ela_result = _run_processor(
            processor_status, "ela",
            analyze_ela, str(path),
            quality=used_ela_quality,
        )

        if _has_jpeg_signature(path):
            jpeg_result = _run_processor(
                processor_status, "jpeg_compression",
                analyze_jpeg_compression, str(path),
            )
        else:
            # JPEG compression characterization does not apply to
            # content that is not actually JPEG.
            jpeg_result = None
            processor_status["jpeg_compression"] = {"status": "skipped"}

        if metadata_result is not None and isinstance(
            metadata_result.get("image_info"), dict
        ):
            image_info = dict(metadata_result["image_info"])
        else:
            image_info = _fallback_image_info(image)

        # Keep descriptive measurements separate from
        # validated forensic conclusions.
        try:
            evidence_result = build_evidence_summary(
                ela=ela_result,
                entropy=entropy_result,
                spatial=spatial_result,
            )
        except Exception:  # noqa: BLE001 - never crash on synthesis
            evidence_result = {
                "assessment": "NOT_DETERMINED",
                "descriptive_measurements": {},
                "experimental_indicators": {},
                "limitations": [],
            }

        result = {
            "file_type": "image",
            "format": "JPEG",
            "image_info": image_info,
            "analysis": {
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
                    else (
                        {"status": "skipped"}
                        if (processor_status.get("jpeg_compression") or {}).get("status") == "skipped"
                        else {"error": _processor_error(processor_status, "jpeg_compression")}
                    )
                ),
                "evidence": evidence_result,
            },
            "status": "analysis_complete",
            "limitations": [
                "Entropy, edge density and spatial variance "
                "are descriptive measurements.",
                "ELA differences do not prove manipulation.",
                "JPEG compression characteristics do not "
                "identify forged regions.",
                "The analysis requires validation on "
                "representative authentic and edited images.",
            ],
        }

        result["examination_record"] = examination_record("JPEG")
        return result

    # NON-JPEG IMAGE PIPELINE
    elif extension in NON_JPEG_IMAGE_EXTENSIONS:
        image = cv2.imread(str(path))

        if image is None:
            raise ValueError("Unable to decode image")

        metadata_result = _run_processor(
            processor_status, "metadata",
            extract_image_metadata, str(path),
        )
        entropy_result = _run_processor(
            processor_status, "entropy",
            analyze_entropy, image,
        )
        spatial_result = _run_processor(
            processor_status, "spatial",
            analyze_spatial, image,
        )

        # JPEG-specific processors do not apply to non-JPEG input.
        processor_status["ela"] = {"status": "skipped"}
        processor_status["jpeg_compression"] = {"status": "skipped"}

        if metadata_result is not None and isinstance(
            metadata_result.get("image_info"), dict
        ):
            image_info = dict(metadata_result["image_info"])
        else:
            image_info = _fallback_image_info(image)

        try:
            evidence_result = build_evidence_summary(
                entropy=entropy_result,
                spatial=spatial_result,
            )
        except Exception:  # noqa: BLE001 - never crash on synthesis
            evidence_result = {
                "assessment": "NOT_DETERMINED",
                "descriptive_measurements": {},
                "experimental_indicators": {},
                "limitations": [],
            }

        format_string = extension.upper()

        result = {
            "file_type": "image",
            "format": format_string,
            "image_info": image_info,
            "analysis": {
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
                "evidence": evidence_result,
            },
            "status": "analysis_complete",
            "limitations": [
                "These measurements are not standalone "
                "manipulation detectors.",
                "JPEG-specific analysis was not applied.",
                "Results require validation against "
                "representative test data.",
            ],
        }

        result["examination_record"] = examination_record(format_string)
        return result

    # PDF PIPELINE
    elif extension == "pdf":
        pdf_result = _run_processor(
            processor_status, "pdf",
            analyze_pdf, str(path),
        )
        pdf_metadata_result = _run_processor(
            processor_status, "pdf_metadata",
            extract_pdf_metadata, str(path),
        )

        pdf_data = pdf_result if pdf_result is not None else {}

        document_consistency = pdf_data.get("document_consistency")

        try:
            evidence_result = build_evidence_summary(
                document_consistency=document_consistency
            )
        except Exception:  # noqa: BLE001 - never crash on synthesis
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
                    pdf_metadata_result, processor_status, "pdf_metadata"
                ),
                "evidence": evidence_result,
            },
            "status": "analysis_complete",
            "limitations": [
                "Page-level statistical differences can "
                "reflect legitimate page layout differences.",
                "Document consistency results are "
                "experimental and require validation.",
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

    result = {
        "file_type": "unknown",
        "format": format_string,
        "status": "unsupported",
    }

    result["examination_record"] = examination_record(format_string)
    return result
