# MODULE LOG: src/processors/pdf.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)

import fitz
import numpy as np
from typing import Any

from src.config import MAX_PDF_PAGES
from src.processors.entropy import analyze_entropy
from src.processors.spatial import analyze_spatial
from src.processors.consistency import (
    analyze_document_consistency
)


# TRACE: Internal helper: page category hint — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _page_category_hint(
    text_char_count: int,
    embedded_image_count: int,
) -> str:
    """Cheap structural hint; NOT a content classification."""

    if text_char_count < 80 and embedded_image_count == 0:
        return "minimal_or_cover"

    if embedded_image_count > 0:
        return "image_or_mixed"

    return "text_heavy"


# TRACE: Analyze pdf — entry, exit, duration, and errors are logged.
@log_call(LOG)
def analyze_pdf(pdf_path: str) -> dict:
    """
    Analyze a PDF page-by-page.

    Each analyzed page is rendered into an image and analyzed
    before moving to the next page. At most MAX_PDF_PAGES pages
    are analyzed; `truncated` reports whether pages were skipped.
    """

    document = fitz.open(pdf_path)

    page_results = []

    try:
        total_pages = len(document)

        pages_to_analyze = min(total_pages, MAX_PDF_PAGES)
        truncated = total_pages > MAX_PDF_PAGES

        for page_number in range(pages_to_analyze):

            page: Any = document.load_page(page_number)

            display_page_number = page_number + 1

            # Render page at controlled resolution
            pixmap = page.get_pixmap(
                matrix=fitz.Matrix(1.5, 1.5),
                alpha=False
            )

            # Convert rendered page into NumPy array
            image = np.frombuffer(
                pixmap.samples,
                dtype=np.uint8
            )

            image = image.reshape(
                pixmap.height,
                pixmap.width,
                pixmap.n
            )

            # PyMuPDF uses RGB; OpenCV expects BGR
            if pixmap.n == 3:
                image = image[:, :, ::-1]

            # Run deterministic analysis
            entropy_result = analyze_entropy(image)
            spatial_result = analyze_spatial(image)

            # Structural facts about the source page (not the render)
            try:
                text_char_count = len(page.get_text("text").strip())
            except Exception:
                text_char_count = 0

            try:
                embedded_image_count = len(page.get_images(full=False))
            except Exception:
                embedded_image_count = 0

            try:
                font_count = len(page.get_fonts(full=False))
            except Exception:
                font_count = 0

            rotation = int(getattr(page, "rotation", 0) or 0)

            page_results.append({
                "page": display_page_number,
                "width": pixmap.width,
                "height": pixmap.height,
                "rotation": rotation,
                "text_char_count": text_char_count,
                "embedded_image_count": embedded_image_count,
                "font_count": font_count,
                "page_category_hint": _page_category_hint(
                    text_char_count,
                    embedded_image_count,
                ),
                "entropy": entropy_result,
                "spatial": spatial_result
            })

    finally:
        document.close()

    # Compare pages against the document baseline
    consistency_result = analyze_document_consistency(
        page_results
    )

    return {
        "total_pages": total_pages,
        "pages_analyzed": pages_to_analyze,
        "truncated": truncated,
        "pages": page_results,
        "document_consistency": consistency_result
    }
