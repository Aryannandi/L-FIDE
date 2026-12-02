import json
import unittest
from pathlib import Path

from src.engine import analyze_file
from src.processors.pdf import analyze_pdf


INPUTS = Path(__file__).resolve().parent / "inputs"
try:
    from tests.fixtures import ensure_inputs
except ModuleNotFoundError:  # direct execution from inside tests/
    from fixtures import ensure_inputs

ensure_inputs()

PDF_PATH = INPUTS / "test.pdf"


class TestPdfPipeline(unittest.TestCase):

    def test_analyze_pdf_structure(self):
        result = analyze_pdf(str(PDF_PATH))

        self.assertIsInstance(result["total_pages"], int)
        self.assertGreaterEqual(result["total_pages"], 1)
        self.assertIn("pages_analyzed", result)
        self.assertIn("truncated", result)
        self.assertIsInstance(result["truncated"], bool)
        self.assertGreaterEqual(result["pages_analyzed"], 1)

        pages = result["pages"]
        self.assertTrue(pages)
        for page in pages:
            self.assertIn("page", page)
            self.assertIn("width", page)
            self.assertIn("height", page)
            self.assertIn("rotation", page)
            self.assertIn("text_char_count", page)
            self.assertIn("embedded_image_count", page)
            self.assertIn("font_count", page)
            self.assertIn("page_category_hint", page)
            self.assertIn(
                page["page_category_hint"],
                {"minimal_or_cover", "text_heavy", "image_or_mixed"},
            )
            self.assertIn("entropy", page)
            self.assertIn("entropy", page["entropy"])
            self.assertIn("edge_density", page["entropy"])
            self.assertIn("spatial", page)
            self.assertIn("spatial_variance", page["spatial"])

        consistency = result["document_consistency"]
        self.assertEqual(
            set(consistency.keys()),
            {"metrics", "page_scores", "review_candidates"},
        )
        self.assertIn("entropy", consistency["metrics"])

        # JSON-serializable
        json.dumps(result)

    def test_analyze_file_pdf(self):
        result = analyze_file(str(PDF_PATH))
        self.assertEqual(result["file_type"], "document")
        self.assertEqual(result["format"], "PDF")
        self.assertEqual(result["status"], "analysis_complete")
        self.assertIn("metadata", result["analysis"])
        self.assertIn("evidence", result["analysis"])
        self.assertEqual(result["analysis"]["evidence"]["assessment"], "NOT_DETERMINED")
        self.assertTrue(result["limitations"])
        json.dumps(result)


class TestImagePipeline(unittest.TestCase):

    def test_analyze_file_jpeg(self):
        jpeg = INPUTS / "test.jpeg"
        result = analyze_file(str(jpeg))
        self.assertEqual(result["file_type"], "image")
        self.assertEqual(result["format"], "JPEG")
        analysis = result["analysis"]
        self.assertIn("image_info", analysis)
        self.assertIn("metadata", analysis)
        self.assertIn("entropy", analysis)
        self.assertIn("spatial", analysis)
        self.assertIn("ela", analysis)
        self.assertIn("jpeg_compression", analysis)
        self.assertIn("evidence", analysis)
        # ELA output is JSON-safe; no raw PIL object
        self.assertNotIn("ela_map", analysis["ela"])
        self.assertTrue(analysis["ela"]["ela_image_base64"].startswith("data:image/png;base64,"))
        json.dumps(result)


if __name__ == "__main__":
    unittest.main()
