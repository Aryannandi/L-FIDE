import fitz
import numpy as np
from typing import Any

from src.processors.entropy import analyze_entropy
from src.processors.spatial import analyze_spatial
from src.processors.consistency import (
    analyze_document_consistency
)


def analyze_pdf(pdf_path: str) -> dict:
    """
    Analyze a PDF page-by-page.

    Each page is rendered into an image and analyzed
    before moving to the next page.
    """

    document = fitz.open(pdf_path)

    page_results = []

    try:
        total_pages = len(document)

        for page_number in range(total_pages):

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

            page_results.append({
                "page": display_page_number,
                "width": pixmap.width,
                "height": pixmap.height,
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
        "pages": page_results,
        "document_consistency": consistency_result
    }