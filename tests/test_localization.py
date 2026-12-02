import unittest
from pathlib import Path

from src.processors.localization import analyze_jpeg_compression


INPUTS = Path(__file__).resolve().parent / "inputs"
try:
    from tests.fixtures import ensure_inputs
except ModuleNotFoundError:  # direct execution from inside tests/
    from fixtures import ensure_inputs

ensure_inputs()

IMAGE_PATH = INPUTS / "test.jpeg"


class TestJpegCompressionLocalization(unittest.TestCase):
    """localization.analyze_jpeg_compression current API."""

    def test_analyze_jpeg_compression(self):
        self.assertTrue(IMAGE_PATH.exists(), f"Image not found: {IMAGE_PATH}")

        result = analyze_jpeg_compression(str(IMAGE_PATH))

        self.assertEqual(result["method"], "jpeg_quantization_dct_analysis")
        self.assertEqual(result["block_size"], 8)
        self.assertGreater(result["block_count"], 0)

        quantization = result["quantization_table"]
        self.assertEqual(len(quantization), 8)
        self.assertTrue(all(len(row) == 8 for row in quantization))

        self.assertIn("candidate_region_count", result)
        self.assertIsInstance(result["candidate_regions"], list)
        self.assertEqual(result["candidate_region_count"], len(result["candidate_regions"]))
        self.assertLessEqual(result["candidate_region_count"], 5)

        # non-overclaiming wording
        note = result["note"].lower()
        self.assertIn("not proof of manipulation", note)

    def test_requires_jpeg(self):
        png = INPUTS / "test.png"
        with self.assertRaises(ValueError):
            analyze_jpeg_compression(str(png))


if __name__ == "__main__":
    unittest.main()
