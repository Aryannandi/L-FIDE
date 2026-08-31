from pathlib import Path

from src.processors.pdf import analyze_pdf


PDF_PATH = Path("tests/inputs/test.pdf")


def test_pdf():

    if not PDF_PATH.exists():
        print(f"PDF not found: {PDF_PATH}")
        return

    result = analyze_pdf(str(PDF_PATH))

    print("\nPDF ANALYSIS")
    print("=" * 40)

    print(
        "Total pages:",
        result["total_pages"]
    )

    for page in result["pages"]:

        print(
            f"\nPage {page['page']}"
        )

        print(
            f"Resolution: "
            f"{page['width']} x {page['height']}"
        )

        print(
            "Entropy:",
            page["entropy"]["entropy"]
        )

        print(
            "Edge density:",
            page["entropy"]["edge_density"]
        )

        print(
            "Structured region:",
            page["entropy"]["structured_region"]
        )

        print(
            "Spatial variance:",
            page["spatial"]["spatial_variance"]
        )

    print("\nDOCUMENT CONSISTENCY")
    print("=" * 40)

    consistency = result["document_consistency"]

    print(
        "Review candidates:",
        consistency["review_candidates"]
    )

    for page in consistency["page_scores"]:

        print(
            f"Page {page['page']}: "
            f"deviation="
            f"{page['overall_deviation']}"
        )


if __name__ == "__main__":
    test_pdf()