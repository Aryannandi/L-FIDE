import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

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
from src.processors.metadata import extract_image_metadata, extract_pdf_metadata
from src.processors.metadata import compute_sha256


# Pillow decompression-bomb protection
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS


SUPPORTED_IMAGE_FORMATS = {
    "jpg", "jpeg", "png", "bmp", "tiff", "tif", "webp"
}

SUPPORTED_DOCUMENT_FORMATS = {"pdf"}

SUPPORTED_VIDEO_FORMATS = {
    "mp4", "avi", "mov", "mkv"
}

# Canonical processor names tracked in examination_record.processor_status
PROCESSOR_NAMES = (
    "metadata",
    "entropy",
    "spatial",
    "ela",
    "jpeg_compression",
    "pdf",
)

IMAGE_LIMITATIONS = [
    "Entropy, edge density and spatial variance "
    "are descriptive measurements.",
    "ELA differences do not prove manipulation.",
    "Metadata fields are self-reported; missing or extra "
    "metadata does not prove manipulation.",
    "JPEG compression characteristics do not "
    "identify forged regions.",
    "The analysis requires validation on "
    "representative authentic and edited images.",
    "Scope is NOT_DETERMINED; no authenticity verdict is produced.",
]

PDF_LIMITATIONS = [
    "Page-level statistical differences can "
    "reflect legitimate page layout differences.",
    "Document consistency results are "
    "experimental and require validation.",
    "Document metadata is self-reported and may be incomplete "
    "or inaccurate; absence does not prove manipulation.",
    "Rendered pages are capped at MAX_PDF_PAGES; truncated "
    "documents are only partially inspected.",
    "Scope is NOT_DETERMINED; no authenticity verdict is produced.",
]


def _run_processor(processor_status: dict, name: str, func) -> object:
    """
    Run one processor in an isolated try/except timing block.

    A single non-critical processor failure must not crash the
    whole examination; failures are recorded honestly in
    processor_status[name].
    """
    started = time.perf_counter()
    try:
        result = func()
    except Exception as exc:  # noqa: BLE001 - isolation boundary
        duration_ms = (time.perf_counter() - started) * 1000.0
        processor_status[name] = {
            "status": "failed",
            "duration_ms": round(duration_ms, 3),
            "error": str(exc) or exc.__class__.__name__,
        }
        return None
    duration_ms = (time.perf_counter() - started) * 1000.0
    processor_status[name] = {
        "status": "succeeded",
        "duration_ms": round(duration_ms, 3),
        "error": None,
    }
    return result


def _mark_skipped(processor_status: dict, name: str) -> None:
    processor_status[name] = {
        "status": "skipped",
        "duration_ms": 0.0,
        "error": None,
    }


def _effective_ela_quality(ela_quality: int | None) -> int:
    if ela_quality is None:
        return ELA_QUALITY
    try:
        return max(1, min(100, int(ela_quality)))
    except (TypeError, ValueError):
        return ELA_QUALITY


def _detect_image_format(path: Path) -> str | None:
    try:
        with Image.open(str(path)) as image:
            return image.format
    except Exception:
        return None


def _has_jpeg_signature(path: Path) -> bool:
    try:
        with open(path, "rb") as handle:
            return handle.read(3) == b"\xff\xd8\xff"
    except OSError:
        return False


def _fallback_image_info(path: Path, extension: str) -> dict:
    """Minimal image_info if the metadata processor itself failed."""
    try:
        with Image.open(str(path)) as image:
            width, height = image.size
            return {
                "detected_format": image.format,
                "width": int(width),
                "height": int(height),
                "color_mode": image.mode,
                "bit_depth": None,
                "has_alpha": image.mode in ("RGBA", "LA", "PA"),
                "orientation": None,
                "icc_profile_present": bool((image.info or {}).get("icc_profile")),
                "icc_profile_description": None,
            }
    except Exception:
        return {
            "detected_format": None,
            "width": None,
            "height": None,
            "color_mode": None,
            "bit_depth": None,
            "has_alpha": None,
            "orientation": None,
            "icc_profile_present": False,
            "icc_profile_description": None,
        }


def _new_examination_id() -> str:
    return str(uuid.uuid4())


def _timestamp_utc() -> str:
    return datetime.now(timezone.utc).isoformat()


def analyze_file(
    file_path: str,
    *,
    ela_quality: int | None = None,
    original_filename: str | None = None,
) -> dict:
    """
    Route a file to its analysis pipeline.

    Measurements and experimental indicators are not
    proof of manipulation. Scope is always NOT_DETERMINED.

    Individual processors (metadata, entropy, spatial, ela,
    jpeg_compression, pdf) run in isolated try/except timing
    blocks; a single non-critical processor failure does not
    crash the whole examination. Every result is JSON-serializable.

    Emits `examination_record` for reproducibility.

    The original file is never modified.
    """

    path = Path(file_path)

    if not path.exists() or not path.is_file():
        raise FileNotFoundError(
            f"File not found: {file_path}"
        )

    extension = path.suffix.lower().lstrip(".")

    # ------------------------------------------------------------------
    # Intake: identity, size, reproducibility context
    # ------------------------------------------------------------------
    sha256 = compute_sha256(str(path))
    size_bytes = int(path.stat().st_size)
    original_name = original_filename if original_filename is not None else path.name
    effective_ela_quality = _effective_ela_quality(ela_quality)

    processor_status: dict = {name: None for name in PROCESSOR_NAMES}

    def _finalize(result: dict, detected_format: str | None) -> dict:
        # Ensure no processor slot was left unset
        for name in PROCESSOR_NAMES:
            if processor_status.get(name) is None:
                _mark_skipped(processor_status, name)

        result["examination_record"] = {
            "examination_id": _new_examination_id(),
            "timestamp_utc": _timestamp_utc(),
            "software_version": APP_VERSION,
            "original_filename": original_name,
            "sha256": sha256,
            "size_bytes": size_bytes,
            "detected_format": detected_format,
            "parameters": {
                "ela_quality": effective_ela_quality,
                "max_pdf_pages": MAX_PDF_PAGES,
                "max_image_pixels": MAX_IMAGE_PIXELS,
            },
            "processor_status": processor_status,
        }
        return result

    # ==================================================================
    # IMAGE PIPELINE (JPEG, PNG, BMP, TIFF, WebP, ...)
    # ==================================================================
    if extension in SUPPORTED_IMAGE_FORMATS:

        # ------------------------------------------------------------------
        # Metadata + identity processor (isolated)
        # ------------------------------------------------------------------
        metadata_result = _run_processor(
            processor_status,
            "metadata",
            lambda: extract_image_metadata(str(path)),
        )

        # ------------------------------------------------------------------
        # Decode for pixel analysis. Undecodable images are a hard error.
        # ------------------------------------------------------------------
        image = cv2.imread(str(path), cv2.IMREAD_COLOR)

        if image is None:
            # Retry after PIL round-trip (e.g. unusual but valid encodings)
            try:
                with Image.open(str(path)) as pil_image:
                    image = cv2.cvtColor(
                        np.asarray(pil_image.convert("RGB")),
                        cv2.COLOR_RGB2BGR,
                    )
            except Exception:
                image = None

        if image is None:
            raise ValueError("Unable to decode image")

        # ------------------------------------------------------------------
        # Populate image_info for ALL image formats
        # ------------------------------------------------------------------
        if isinstance(metadata_result, dict) and metadata_result.get("image_info"):
            image_info = metadata_result["image_info"]
        else:
            image_info = _fallback_image_info(path, extension)

        detected_format = (
            image_info.get("detected_format")
            or _detect_image_format(path)
            or extension.upper()
        )

        # A real JPEG (by content) drives JPEG-specific processing,
        # regardless of filename extension.
        is_jpeg = detected_format == "JPEG" or (
            extension in {"jpg", "jpeg"} and _has_jpeg_signature(path)
        )

        # ------------------------------------------------------------------
        # entropy (isolated)
        # ------------------------------------------------------------------
        entropy_result = _run_processor(
            processor_status,
            "entropy",
            lambda: analyze_entropy(image),
        )

        # ------------------------------------------------------------------
        # spatial (isolated)
        # ------------------------------------------------------------------
        spatial_result = _run_processor(
            processor_status,
            "spatial",
            lambda: analyze_spatial(image),
        )

        # ------------------------------------------------------------------
        # ELA (isolated). Works on any image; the original file is untouched.
        # ------------------------------------------------------------------
        ela_result = _run_processor(
            processor_status,
            "ela",
            lambda: analyze_ela(str(path), quality=effective_ela_quality),
        )

        # ------------------------------------------------------------------
        # JPEG compression characterization (isolated; JPEG only)
        # ------------------------------------------------------------------
        if is_jpeg:
            jpeg_result = _run_processor(
                processor_status,
                "jpeg_compression",
                lambda: analyze_jpeg_compression(str(path)),
            )
        else:
            jpeg_result = None
            _mark_skipped(processor_status, "jpeg_compression")

        _mark_skipped(processor_status, "pdf")

        # ELA result for output: strip non-JSON-serializable PIL image.
        ela_output = None
        if isinstance(ela_result, dict):
            ela_output = {
                key: value
                for key, value in ela_result.items()
                if key != "ela_map"
            }

        # ------------------------------------------------------------------
        # Evidence summary (non-critical)
        # ------------------------------------------------------------------
        evidence_result = build_evidence_summary(
            ela=ela_result if isinstance(ela_result, dict) else None,
            entropy=entropy_result if isinstance(entropy_result, dict) else None,
            spatial=spatial_result if isinstance(spatial_result, dict) else None,
        )

        analysis = {
            "image_info": image_info,
            "metadata": metadata_result,
            "entropy": entropy_result,
            "spatial": spatial_result,
            "ela": ela_output,
            "jpeg_compression": jpeg_result if is_jpeg else None,
            "evidence": evidence_result,
        }

        # `format`: honest, content-detected format
        fmt = detected_format.upper() if isinstance(detected_format, str) else extension.upper()

        return _finalize({
            "file_type": "image",
            "format": fmt,
            "analysis": analysis,
            "status": "analysis_complete",
            "limitations": list(IMAGE_LIMITATIONS),
        }, detected_format)

    # ==================================================================
    # PDF PIPELINE
    # ==================================================================
    elif extension in SUPPORTED_DOCUMENT_FORMATS:

        metadata_result = _run_processor(
            processor_status,
            "metadata",
            lambda: extract_pdf_metadata(str(path)),
        )

        pdf_result = _run_processor(
            processor_status,
            "pdf",
            lambda: analyze_pdf(str(path)),
        )

        # Pixel-level processors do not apply to documents at this level
        _mark_skipped(processor_status, "entropy")
        _mark_skipped(processor_status, "spatial")
        _mark_skipped(processor_status, "ela")
        _mark_skipped(processor_status, "jpeg_compression")

        evidence_result = build_evidence_summary(
            document_consistency=(
                pdf_result.get("document_consistency")
                if isinstance(pdf_result, dict)
                else None
            )
        )

        analysis = {
            **(pdf_result if isinstance(pdf_result, dict) else {}),
            "metadata": metadata_result,
            "evidence": evidence_result,
        }

        return _finalize({
            "file_type": "document",
            "format": "PDF",
            "analysis": analysis,
            "status": "analysis_complete",
            "limitations": list(PDF_LIMITATIONS),
        }, "PDF")

    # ==================================================================
    # VIDEO PIPELINE (not implemented)
    # ==================================================================
    elif extension in SUPPORTED_VIDEO_FORMATS:
        for name in PROCESSOR_NAMES:
            _mark_skipped(processor_status, name)

        return _finalize({
            "file_type": "video",
            "format": extension.upper(),
            "analysis": {},
            "status": "pipeline_pending",
            "limitations": [
                "Video analysis is not implemented yet.",
                "No measurements are produced for video input.",
            ],
            "message": "Video analysis is not implemented yet.",
        }, extension.upper())

    # ==================================================================
    # UNKNOWN
    # ==================================================================
    for name in PROCESSOR_NAMES:
        _mark_skipped(processor_status, name)

    return _finalize({
        "file_type": "unknown",
        "format": extension or "unknown",
        "analysis": {},
        "status": "unsupported",
        "limitations": [
            "This file type is not supported; no analysis was performed.",
        ],
    }, extension or "unknown")
