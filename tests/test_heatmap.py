import unittest
from pathlib import Path

import cv2
import numpy as np

from src.processors.heatmap import (
    create_deviation_map,
    draw_top_regions,
)


INPUTS = Path(__file__).resolve().parent / "inputs"
try:
    from tests.fixtures import ensure_inputs
except ModuleNotFoundError:  # direct execution from inside tests/
    from fixtures import ensure_inputs

ensure_inputs()

OUTPUT_DIR = Path(__file__).resolve().parent / "outputs"
IMAGE_PATH = INPUTS / "test.jpg"


def _tiles():
    return [
        {"x": 0, "y": 0, "width": 8, "height": 8, "overall_deviation": 0.5},
        {"x": 8, "y": 0, "width": 8, "height": 8, "overall_deviation": 3.2},
        {"x": 0, "y": 8, "width": 8, "height": 8, "overall_deviation": 1.0},
        {"x": 8, "y": 8, "width": 8, "height": 8, "overall_deviation": 0.1},
    ]


class TestHeatmap(unittest.TestCase):
    """create_deviation_map / draw_top_regions current API."""

    def test_create_deviation_map(self):
        image = np.zeros((16, 16, 3), dtype=np.uint8)
        result = create_deviation_map(image, _tiles())
        self.assertIsInstance(result, np.ndarray)
        self.assertEqual(result.shape, image.shape)
        self.assertEqual(result.dtype, np.uint8)

    def test_create_deviation_map_empty_tiles_returns_copy(self):
        image = np.full((16, 16, 3), 127, dtype=np.uint8)
        result = create_deviation_map(image, [])
        self.assertEqual(result.shape, image.shape)
        np.testing.assert_array_equal(result, image)
        # returns a copy, not the same array
        self.assertIsNot(result, image)

    def test_draw_top_regions(self):
        image = np.full((16, 16, 3), 255, dtype=np.uint8)
        result = draw_top_regions(image, _tiles()[:1])
        self.assertIsInstance(result, np.ndarray)
        self.assertEqual(result.shape, image.shape)
        self.assertEqual(result.dtype, np.uint8)
        # original image is not mutated
        np.testing.assert_array_equal(image, np.full((16, 16, 3), 255, dtype=np.uint8))

    def test_outputs_written(self):
        if not IMAGE_PATH.exists():
            self.skipTest(f"Image not found: {IMAGE_PATH}")
        image = cv2.imread(str(IMAGE_PATH))
        self.assertIsNotNone(image)

        OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        h, w = image.shape[:2]
        tiles = [
            {"x": 0, "y": 0, "width": w // 2, "height": h // 2, "overall_deviation": 0.4},
            {"x": w // 2, "y": h // 2, "width": w - w // 2, "height": h - h // 2, "overall_deviation": 2.9},
        ]

        deviation_map = create_deviation_map(image, tiles)
        self.assertTrue(cv2.imwrite(str(OUTPUT_DIR / "deviation_map.jpg"), deviation_map))

        top_regions = draw_top_regions(image, tiles[1:])
        self.assertTrue(cv2.imwrite(str(OUTPUT_DIR / "top_regions.jpg"), top_regions))


if __name__ == "__main__":
    unittest.main()
