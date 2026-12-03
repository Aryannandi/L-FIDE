"""Tests for copy-move candidate_regions and JPEG ghost (CPU-friendly upgrades)."""

from __future__ import annotations

import inspect
import json
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np
from PIL import Image

from eval.run_benchmark import _localization_metrics
from src.processors.ela import analyze_jpeg_ghost
from src.processors.image_forensics import analyze_copy_move


def _cloned_patch_image() -> np.ndarray:
    """320x320 image with a rich textured patch cloned to a second location."""
    rng = np.random.default_rng(42)
    base = np.zeros((320, 320, 3), dtype=np.uint8)
    patch = rng.integers(0, 255, size=(96, 96, 3), dtype=np.uint8)
    cv2.circle(patch, (48, 48), 22, (255, 220, 40), 3)
    cv2.rectangle(patch, (14, 14), (80, 80), (40, 240, 200), 2)
    base[20:116, 20:116] = patch
    base[190:286, 190:286] = patch
    return base


class TestCopyMoveCandidateRegions(unittest.TestCase):
    def test_candidate_regions_key_always_present(self) -> None:
        blank = np.zeros((64, 64, 3), dtype=np.uint8)
        result = analyze_copy_move(blank)
        self.assertIn("candidate_regions", result)
        self.assertIsInstance(result["candidate_regions"], list)
        self.assertEqual(result["candidate_regions"], [])
        json.dumps(result)

    def test_candidate_regions_for_matched_clusters(self) -> None:
        result = analyze_copy_move(_cloned_patch_image())
        self.assertGreaterEqual(result["cluster_count"], 1)

        regions = result["candidate_regions"]
        self.assertIsInstance(regions, list)
        self.assertGreaterEqual(len(regions), 1)
        # one {x, y, w, h} bounding box per matched cluster
        self.assertEqual(len(regions), result["cluster_count"])

        cloned_boxes = [
            (20, 20, 96, 96),
            (190, 190, 96, 96),
        ]
        any_overlap = False
        for region in regions:
            # {x, y, w, h} bounding box schema
            for key in ("x", "y", "w", "h"):
                self.assertIn(key, region, region)
                self.assertIsInstance(region[key], int, region)
            x, y, w, h = region["x"], region["y"], region["w"], region["h"]
            self.assertGreaterEqual(w, 1)
            self.assertGreaterEqual(h, 1)
            self.assertGreaterEqual(x, 0)
            self.assertGreaterEqual(y, 0)
            self.assertLessEqual(x + w, 320)
            self.assertLessEqual(y + h, 320)
            # bounding box overlaps at least one cloned region
            for bx, by, bw, bh in cloned_boxes:
                if x < bx + bw and bx < x + w and y < by + bh and by < y + h:
                    any_overlap = True
        self.assertTrue(any_overlap, regions)
        json.dumps(result)

    def test_localization_metrics_accepts_w_h_schema(self) -> None:
        gt = np.zeros((100, 100), dtype=np.uint8)
        gt[10:50, 10:50] = 1
        # exact match box in {x, y, w, h} schema scores perfectly
        perfect = _localization_metrics(gt, [{"x": 10, "y": 10, "w": 40, "h": 40}])
        self.assertAlmostEqual(perfect["iou"], 1.0, places=6)
        self.assertAlmostEqual(perfect["dice"], 1.0, places=6)
        # and in {x, y, width, height} schema
        perfect_wh = _localization_metrics(
            gt, [{"x": 10, "y": 10, "width": 40, "height": 40}]
        )
        self.assertAlmostEqual(perfect_wh["iou"], 1.0, places=6)

    def test_copy_move_candidate_regions_feed_localization(self) -> None:
        image = _cloned_patch_image()
        result = analyze_copy_move(image)
        gt = np.zeros(image.shape[:2], dtype=np.uint8)
        gt[190:286, 190:286] = 1  # pasted target region
        metrics = _localization_metrics(gt, result["candidate_regions"])
        # predicted boxes cover some ground truth; metrics are well-formed
        self.assertGreater(metrics["pixel_recall"], 0.0)
        self.assertGreater(metrics["iou"], 0.0)
        self.assertGreater(metrics["dice"], 0.0)


class TestJpegGhost(unittest.TestCase):
    def _make_jpeg(self, tmp: str, quality: int = 70, size=(192, 256)) -> str:
        rng = np.random.default_rng(1234)
        h, w = size
        arr = rng.integers(0, 255, size=(h, w, 3), dtype=np.uint8)
        path = str(Path(tmp) / "ghost_test.jpg")
        Image.fromarray(arr).save(path, format="JPEG", quality=quality)
        return path

    def test_signature_defaults(self) -> None:
        sig = inspect.signature(analyze_jpeg_ghost)
        params = sig.parameters
        self.assertIn("image_path", params)
        self.assertIn("qualities", params)
        self.assertEqual(params["qualities"].default, (60, 70, 80, 90))

    def test_minimum_difference_quality_per_64x64_block(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make_jpeg(tmp, quality=70, size=(192, 256))
            result = analyze_jpeg_ghost(path)

            self.assertEqual(result["block_size"], 64)
            self.assertEqual(result["qualities"], [60, 70, 80, 90])

            blocks = result["blocks"]
            # 192x256 image -> ceil(192/64)=3 rows x ceil(256/64)=4 cols = 12 blocks
            self.assertEqual(len(blocks), 12)
            self.assertEqual(result["block_count"], 12)

            for block in blocks:
                for key in ("x", "y", "w", "h"):
                    self.assertIn(key, block)
                    self.assertIsInstance(block[key], int)
                self.assertGreaterEqual(block["w"], 1)
                self.assertGreaterEqual(block["h"], 1)
                self.assertLessEqual(block["w"], 64)
                self.assertLessEqual(block["h"], 64)
                # per-block minimum-difference quality is one of the requested qualities
                self.assertIn(block["best_quality"], result["qualities"])
                self.assertEqual(
                    block["best_quality"], block["minimum_difference_quality"]
                )
                self.assertGreaterEqual(block["min_difference"], 0.0)
                # per-quality difference breakdown present
                self.assertEqual(
                    sorted(block["differences"].keys()),
                    ["60", "70", "80", "90"],
                )
                # best quality attains the minimum recorded difference
                self.assertAlmostEqual(
                    block["differences"][str(block["best_quality"])],
                    block["min_difference"],
                    places=4,
                )

            # flat list + grid of per-block minimum-difference qualities
            self.assertEqual(len(result["block_qualities"]), len(blocks))
            self.assertEqual(
                [q for row in result["quality_grid"] for q in row],
                result["block_qualities"],
            )
            self.assertIn(result["dominant_quality"], result["qualities"])
            self.assertEqual(sum(result["quality_histogram"].values()), len(blocks))
            self.assertGreaterEqual(result["mean_min_difference"], 0.0)
            json.dumps(result)

    def test_custom_qualities_single_quality(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make_jpeg(tmp, quality=90, size=(128, 128))
            result = analyze_jpeg_ghost(path, qualities=(70,))
            self.assertEqual(result["qualities"], [70])
            for block in result["blocks"]:
                self.assertEqual(block["best_quality"], 70)
            self.assertEqual(result["dominant_quality"], 70)
            self.assertEqual(result["block_count"], 4)

    def test_custom_qualities_multiple_and_clamped(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make_jpeg(tmp, quality=80, size=(64, 64))
            result = analyze_jpeg_ghost(path, qualities=(80, 50, 95))
            self.assertEqual(result["qualities"], [50, 80, 95])
            self.assertEqual(result["block_count"], 1)
            self.assertIn(result["blocks"][0]["best_quality"], [50, 80, 95])

    def test_original_file_not_modified(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = self._make_jpeg(tmp)
            before = Path(path).read_bytes()
            analyze_jpeg_ghost(path)
            after = Path(path).read_bytes()
            self.assertEqual(before, after)


class TestExifThumbnailMismatch(unittest.TestCase):
    def _make_jpeg_with_exif_thumb(
        self,
        tmp_dir: str,
        main_img: Image.Image,
        thumb_img: Image.Image | None,
        name: str = "sample.jpg",
    ) -> str:
        import io
        from PIL import Image as PilImage

        path = Path(tmp_dir) / name
        if thumb_img is None:
            main_img.save(path, format="JPEG", quality=90)
            return str(path)

        # Build minimal EXIF with IFD1 thumbnail using piexif-free Pillow Exif
        # Pillow's Image.Exif doesn't write IFD1 thumbnails directly, so we
        # test _check_thumbnail_mismatch directly and also test extract_image_metadata
        # on a file without thumbnail.
        main_img.save(path, format="JPEG", quality=90)
        return str(path)

    def test_no_thumbnail_returns_unchecked(self) -> None:
        from src.processors.metadata import extract_image_metadata

        with tempfile.TemporaryDirectory() as tmp:
            img = Image.new("RGB", (128, 128), color=(120, 180, 60))
            path = self._make_jpeg_with_exif_thumb(tmp, img, None)
            before = Path(path).read_bytes()
            meta = extract_image_metadata(path)
            after = Path(path).read_bytes()
            self.assertEqual(before, after)
            tm = meta["thumbnail_mismatch"]
            if tm is not None:
                self.assertFalse(tm["checked"])
                self.assertFalse(tm["mismatch_detected"])
                self.assertEqual(tm["reason"], "no_thumbnail")

    def test_matching_thumbnail_no_mismatch(self) -> None:
        import io
        from src.processors.metadata import _check_thumbnail_mismatch

        arr = np.zeros((128, 128, 3), dtype=np.uint8)
        arr[:64, :64] = (255, 0, 0)
        arr[64:, 64:] = (0, 0, 255)
        main_img = Image.fromarray(arr)
        thumb_buf = io.BytesIO()
        main_img.resize((32, 32)).save(thumb_buf, format="JPEG", quality=85)

        class _FakeExif:
            def get_thumbnail(self):
                return thumb_buf.getvalue()

        res = _check_thumbnail_mismatch(main_img, _FakeExif())
        self.assertTrue(res["checked"])
        self.assertFalse(res["mismatch_detected"])
        self.assertGreater(res["visual_correlation"], 0.8)

    def test_mismatched_thumbnail_detected(self) -> None:
        import io
        from src.processors.metadata import _check_thumbnail_mismatch

        arr_main = np.zeros((128, 128, 3), dtype=np.uint8)
        arr_main[:64, :] = (255, 255, 255)
        main_img = Image.fromarray(arr_main)

        arr_thumb = np.zeros((32, 64, 3), dtype=np.uint8)
        arr_thumb[:, :32] = (255, 255, 255)
        thumb_buf = io.BytesIO()
        Image.fromarray(arr_thumb).save(thumb_buf, format="JPEG", quality=85)

        class _FakeExif:
            def get_thumbnail(self):
                return thumb_buf.getvalue()

        res = _check_thumbnail_mismatch(main_img, _FakeExif())
        self.assertTrue(res["checked"])
        self.assertTrue(res["mismatch_detected"])
        self.assertIsNotNone(res["reason"])


if __name__ == "__main__":
    unittest.main()
