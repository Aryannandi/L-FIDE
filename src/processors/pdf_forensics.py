"""Deep PDF structural, revision, font/text-layer, and embedded-image forensics.

Everything here inspects the PDF container and extracted objects read-only.
Structural observations (multiple %%EOF revisions, mixed fonts, or embedded
image differences) can arise from legitimate workflows (signing, saving,
combining PDFs) and are never standalone proof of forgery.
"""

from __future__ import annotations
# MODULE LOG: src/processors/pdf_forensics.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import hashlib
import re
import tempfile
from collections import defaultdict
from pathlib import Path
from typing import Any

import cv2
import fitz
import numpy as np

from src.config import ELA_QUALITY, MAX_IMAGE_PIXELS, MAX_PDF_PAGES
from src.processors.ela import analyze_ela
from src.processors.entropy import analyze_entropy
from src.processors.spatial import analyze_spatial


MAX_EMBEDDED_IMAGES_INSPECTED = 10
MAX_EMBEDDED_IMAGE_BYTES = 10 * 1024 * 1024  # 10 MB safety cap per object
_PDF_DATE_RE = re.compile(r"D:(\d{4})(\d{2})?(\d{2})?(\d{2})?(\d{2})?(\d{2})?")


# TRACE: Internal helper: parse pdf date key — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _parse_pdf_date_key(raw: str | None) -> str | None:
    """Internal helper: parse pdf date key. Logs entry, exit, duration, and errors."""
    if not raw or not isinstance(raw, str):
        return None
    match = _PDF_DATE_RE.search(raw)
    if not match:
        return None
    parts = [match.group(1)]
    for idx in range(2, 7):
        parts.append(match.group(idx) or "00")
    return "".join(parts)


# TRACE: Internal helper: scan revisions — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _scan_revisions(pdf_path: str) -> dict[str, Any]:
    """Scan raw PDF bytes for %%EOF markers and /Prev xref pointers."""

    raw = Path(pdf_path).read_bytes()
    eof_offsets = [m.start() for m in re.finditer(rb"%%EOF", raw)]
    prev_count = len(re.findall(rb"/Prev\s+\d+", raw))

    segments = []
    prev_end = 0
    for idx, off in enumerate(eof_offsets, start=1):
        end_pos = off + 5
        segments.append({
            "revision": idx,
            "start_byte": prev_end,
            "eof_offset": off,
            "byte_length": end_pos - prev_end,
        })
        prev_end = end_pos

    incremental = len(eof_offsets) > 1 or prev_count > 0

    return {
        "file_bytes": len(raw),
        "eof_marker_count": len(eof_offsets),
        "prev_xref_count": prev_count,
        "incremental_update_detected": incremental,
        "revision_segments": segments[:20],
        "note": (
            "Multiple %%EOF markers or /Prev xref pointers indicate incremental "
            "updates. Legitimate PDF signing, form filling, and incremental saves "
            "also create revisions; this is structural context, not proof of tampering."
        ),
    }


# TRACE: Internal helper: inspect text and fonts — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _inspect_text_and_fonts(document: fitz.Document, pages_to_inspect: int) -> dict[str, Any]:
    """Inspect per-page font families, sizes, and potential hidden/tiny spans."""

    page_observations = []
    global_fonts: set[str] = set()
    unusual_pages: list[int] = []

    for page_idx in range(pages_to_inspect):
        page_num = page_idx + 1
        try:
            page = document.load_page(page_idx)
            text_dict = page.get_text("dict") or {}
        except Exception:
            continue

        fonts_on_page: set[str] = set()
        sizes_on_page: set[float] = set()
        tiny_span_count = 0
        white_text_count = 0
        span_count = 0

        for block in text_dict.get("blocks", []):
            if block.get("type") != 0:
                continue
            for line in block.get("lines", []):
                for span in line.get("spans", []):
                    text = (span.get("text") or "").strip()
                    if not text:
                        continue
                    span_count += 1
                    font_name = str(span.get("font") or "unknown")
                    fonts_on_page.add(font_name)
                    global_fonts.add(font_name)

                    size = float(span.get("size") or 0.0)
                    sizes_on_page.add(round(size, 1))
                    if 0.0 <= size < 2.0:
                        tiny_span_count += 1

                    color = span.get("color")
                    if isinstance(color, int) and color >= 0xF8F8F8:
                        white_text_count += 1

        flagged_reasons = []
        if len(fonts_on_page) >= 6:
            flagged_reasons.append(f"high_font_diversity ({len(fonts_on_page)} fonts)")
        if tiny_span_count > 0:
            flagged_reasons.append(f"tiny_text_spans ({tiny_span_count})")
        if white_text_count > 0:
            flagged_reasons.append(f"near_white_text_spans ({white_text_count})")

        if flagged_reasons:
            unusual_pages.append(page_num)

        page_observations.append({
            "page": page_num,
            "span_count": span_count,
            "font_count": len(fonts_on_page),
            "fonts": sorted(fonts_on_page)[:15],
            "font_size_count": len(sizes_on_page),
            "tiny_span_count": tiny_span_count,
            "near_white_text_count": white_text_count,
            "structural_flags": flagged_reasons,
        })

    return {
        "pages_inspected": pages_to_inspect,
        "unique_font_count": len(global_fonts),
        "unique_fonts": sorted(global_fonts)[:40],
        "pages_with_structural_flags": unusual_pages,
        "page_observations": page_observations,
        "note": (
            "Font diversity, tiny spans, or light-colored text can reflect "
            "legitimate design, OCR layers, or watermarks. Review visually."
        ),
    }


# TRACE: Internal helper: inspect embedded images — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _inspect_embedded_images(document: fitz.Document, pages_to_inspect: int) -> dict[str, Any]:
    """Extract unique embedded images and run deterministic measurements on them."""

    xref_pages: dict[int, list[int]] = defaultdict(list)
    for page_idx in range(pages_to_inspect):
        page_num = page_idx + 1
        try:
            page = document.load_page(page_idx)
            imgs = page.get_images(full=True) or []
        except Exception:
            imgs = []
        for entry in imgs:
            xref = int(entry[0])
            if page_num not in xref_pages[xref]:
                xref_pages[xref].append(page_num)

    total_unique = len(xref_pages)
    inspected = []

    for xref in list(xref_pages.keys())[:MAX_EMBEDDED_IMAGES_INSPECTED]:
        try:
            extracted = document.extract_image(xref)
        except Exception as exc:
            inspected.append({
                "xref": xref,
                "pages": xref_pages[xref],
                "error": str(exc),
            })
            continue

        if not extracted or not extracted.get("image"):
            continue

        img_bytes: bytes = extracted["image"]
        ext = str(extracted.get("ext") or "bin").lower()
        width = int(extracted.get("width") or 0)
        height = int(extracted.get("height") or 0)

        record: dict[str, Any] = {
            "xref": xref,
            "pages": xref_pages[xref],
            "ext": ext,
            "width": width,
            "height": height,
            "colorspace": extracted.get("cs-name") or extracted.get("colorspace"),
            "size_bytes": len(img_bytes),
            "sha256": hashlib.sha256(img_bytes).hexdigest(),
        }

        if len(img_bytes) > MAX_EMBEDDED_IMAGE_BYTES or (width * height) > MAX_IMAGE_PIXELS:
            record["skipped_reason"] = "exceeds safety size or pixel limit"
            inspected.append(record)
            continue

        # Decode with OpenCV from memory (read-only)
        arr = np.frombuffer(img_bytes, dtype=np.uint8)
        decoded = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if decoded is not None:
            record["entropy"] = analyze_entropy(decoded)
            record["spatial"] = analyze_spatial(decoded)

        if ext in ("jpg", "jpeg"):
            try:
                with tempfile.NamedTemporaryFile(suffix=".jpg", delete=False) as tmp:
                    tmp.write(img_bytes)
                    tmp_path = Path(tmp.name)
                try:
                    ela = analyze_ela(str(tmp_path), quality=ELA_QUALITY)
                    record["ela"] = {
                        "quality": ela.get("quality"),
                        "mean_residual": ela.get("mean_residual"),
                        "max_residual": ela.get("max_residual"),
                        "nonzero_ratio": ela.get("nonzero_ratio"),
                        "ela_image_base64": ela.get("ela_image_base64"),
                    }
                finally:
                    tmp_path.unlink(missing_ok=True)
            except Exception as exc:
                record["ela_error"] = str(exc)

        inspected.append(record)

    return {
        "total_unique_images": total_unique,
        "inspected_image_count": len(inspected),
        "truncated": total_unique > MAX_EMBEDDED_IMAGES_INSPECTED,
        "images": inspected,
        "note": (
            "Embedded images may have been re-encoded by the PDF producer. "
            "Differences between embedded images do not prove manipulation."
        ),
    }


# TRACE: Internal helper: metadata consistency — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _metadata_consistency(document: fitz.Document) -> dict[str, Any]:
    """Internal helper: metadata consistency. Logs entry, exit, duration, and errors."""
    metadata = document.metadata or {}
    creation_raw = metadata.get("creationDate")
    mod_raw = metadata.get("modDate")
    creator = (metadata.get("creator") or "").strip()
    producer = (metadata.get("producer") or "").strip()

    observations = []
    c_key = _parse_pdf_date_key(creation_raw)
    m_key = _parse_pdf_date_key(mod_raw)
    if c_key and m_key:
        if m_key < c_key:
            observations.append("Modification date precedes CreationDate (possible clock skew or manual metadata edit).")
        elif m_key > c_key:
            observations.append("Modification date is later than CreationDate (file was updated or re-saved after creation).")

    if creator and producer and creator.lower() != producer.lower():
        observations.append(f"Creator ('{creator}') differs from Producer ('{producer}').")

    if not creation_raw and not mod_raw:
        observations.append("Both CreationDate and ModDate are absent.")

    return {
        "creation_date": creation_raw or None,
        "modification_date": mod_raw or None,
        "creator": creator or None,
        "producer": producer or None,
        "observations": observations,
    }


# TRACE: Analyze pdf forensics — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_pdf_forensics(pdf_path: str) -> dict[str, Any]:
    """Run deep structural, revision, font, and embedded-image PDF analysis."""

    revisions = _scan_revisions(pdf_path)

    document = fitz.open(pdf_path)
    try:
        total_pages = len(document)
        pages_to_inspect = min(total_pages, MAX_PDF_PAGES)

        font_text = _inspect_text_and_fonts(document, pages_to_inspect)
        embedded_images = _inspect_embedded_images(document, pages_to_inspect)
        metadata_consistency = _metadata_consistency(document)
    finally:
        document.close()

    return {
        "method": "pdf_deep_structural_forensics",
        "validated": False,
        "revisions": revisions,
        "font_and_text_analysis": font_text,
        "embedded_images": embedded_images,
        "metadata_consistency": metadata_consistency,
        "note": (
            "Deep PDF structural inspection (revisions, embedded images, fonts, "
            "and metadata consistency). These are examination leads, not proof of forgery."
        ),
    }
