"""Tests for advanced L-FDIE modules: multi-signal image forensics, deep PDF
forensics, 2-image comparison, SQLite persistence, embedded report visuals,
new API endpoints, and benchmark evaluation.
"""

from __future__ import annotations

import asyncio
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import fitz
import numpy as np
from starlette.datastructures import UploadFile

from src import storage
from src.app import (
    api_delete_examination,
    api_get_examination,
    api_list_examinations,
    api_update_notes,
    compare_two_images,
)
from src.engine import analyze_file
from src.launcher import check_dependencies
from src.processors.compare import compare_images
from src.processors.image_forensics import (
    analyze_copy_move,
    analyze_frequency_and_channels,
    analyze_noise_residual,
)
from src.processors.pdf_forensics import analyze_pdf_forensics
from src.report import build_examination_pdf


INPUTS = Path(__file__).resolve().parent / "inputs"
try:
    from tests.fixtures import ensure_inputs
except ModuleNotFoundError:  # direct execution from inside tests/
    from fixtures import ensure_inputs

ensure_inputs()

TEST_JPG = INPUTS / "test.jpg"
TEST_JPEG = INPUTS / "test.jpeg"
TEST_PNG = INPUTS / "test.png"
TEST_PDF = INPUTS / "test.pdf"


def _run(coro):
    return asyncio.run(coro)


def _upload(filename: str, data: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(data))


class TestImageForensicsPack(unittest.TestCase):

    def test_noise_residual_and_fft_on_real_image(self):
        img = cv2.imread(str(TEST_JPEG), cv2.IMREAD_COLOR)
        self.assertIsNotNone(img)

        noise = analyze_noise_residual(img)
        self.assertEqual(noise["method"], "edge_masked_immerkaer_noise_inconsistency")
        self.assertFalse(noise["validated"])
        self.assertGreater(noise["tile_count"], 0)
        self.assertTrue(noise["noise_map_base64"].startswith("data:image/png;base64,"))

        freq = analyze_frequency_and_channels(img)
        self.assertEqual(freq["method"], "fft2d_spectrum_and_channels")
        self.assertTrue(freq["fft_image_base64"].startswith("data:image/png;base64,"))
        self.assertIn("red", freq["channels"])
        self.assertIn("luminance_y", freq["channels"])
        json.dumps(noise)
        json.dumps(freq)

    def test_copy_move_detects_cloned_textured_patch(self):
        rng = np.random.default_rng(42)
        base = np.zeros((320, 320, 3), dtype=np.uint8)
        # Create rich unique textured patch at top-left and clone it to bottom-right
        patch = rng.integers(0, 255, size=(96, 96, 3), dtype=np.uint8)
        cv2.circle(patch, (48, 48), 22, (255, 220, 40), 3)
        cv2.rectangle(patch, (14, 14), (80, 80), (40, 240, 200), 2)
        base[20:116, 20:116] = patch
        base[190:286, 190:286] = patch

        cm = analyze_copy_move(base)
        self.assertEqual(cm["method"], "orb_keypoint_copymove")
        self.assertFalse(cm["validated"])
        self.assertGreaterEqual(cm["cluster_count"], 1)
        self.assertTrue(cm["copymove_map_base64"].startswith("data:image/png;base64,"))
        json.dumps(cm)


class TestDeepPdfForensics(unittest.TestCase):

    def test_deep_pdf_forensics_on_test_pdf(self):
        res = analyze_pdf_forensics(str(TEST_PDF))
        self.assertEqual(res["method"], "pdf_deep_structural_forensics")
        self.assertGreaterEqual(res["revisions"]["eof_marker_count"], 1)
        self.assertIn("font_and_text_analysis", res)
        self.assertIn("embedded_images", res)
        self.assertIn("metadata_consistency", res)
        json.dumps(res)

    def test_incremental_revision_and_embedded_jpeg_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            pdf_path = Path(tmp) / "rev.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Original Invoice $100")
            # Insert a real JPEG into the PDF
            jpeg_bytes = TEST_JPEG.read_bytes()
            page.insert_image(fitz.Rect(72, 100, 272, 200), stream=jpeg_bytes)
            doc.save(str(pdf_path))
            doc.close()

            # Append an incremental revision
            doc2 = fitz.open(str(pdf_path))
            doc2[0].insert_text((72, 240), "Amended Line")
            doc2.save(str(pdf_path), incremental=True, encryption=fitz.PDF_ENCRYPT_KEEP)
            doc2.close()

            res = analyze_pdf_forensics(str(pdf_path))
            self.assertGreaterEqual(res["revisions"]["eof_marker_count"], 2)
            self.assertTrue(res["revisions"]["incremental_update_detected"])
            self.assertGreaterEqual(res["embedded_images"]["inspected_image_count"], 1)
            first_img = res["embedded_images"]["images"][0]
            self.assertIn("sha256", first_img)
            self.assertIn("ela", first_img)
            self.assertTrue(first_img["ela"]["ela_image_base64"].startswith("data:image/png;base64,"))


class TestReportEmbeddedVisuals(unittest.TestCase):

    def test_pdf_report_embeds_derived_visualizations(self):
        examination = analyze_file(str(TEST_JPEG))
        pdf_bytes = build_examination_pdf(examination, "Visual check note")
        self.assertTrue(pdf_bytes.startswith(b"%PDF-"))
        doc = fitz.open("pdf", pdf_bytes)
        try:
            total_images = sum(len(doc[i].get_images()) for i in range(len(doc)))
            self.assertGreaterEqual(total_images, 4)
        finally:
            doc.close()


class TestCompareAndStorage(unittest.TestCase):

    def test_compare_identical_and_modified_images(self):
        same = compare_images(str(TEST_JPEG), str(TEST_JPEG), name_a="a.jpeg", name_b="b.jpeg")
        self.assertTrue(same["identical_bytes"])
        self.assertEqual(same["metrics"]["mean_abs_diff"], 0.0)
        self.assertIsNone(same["metrics"]["psnr_db"])

        diff = compare_images(str(TEST_JPEG), str(TEST_PNG), name_a="a.jpeg", name_b="b.png")
        self.assertFalse(diff["identical_bytes"])
        self.assertGreater(diff["metrics"]["mean_abs_diff"], 0.0)
        self.assertTrue(diff["visualizations"]["diff_map_base64"].startswith("data:image/png;base64,"))
        json.dumps(diff)

    def test_sqlite_storage_crud(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "test_lfdie.db"
            exam = analyze_file(str(TEST_JPEG))
            wrapper = {
                "filename": "test.jpeg",
                "size_bytes": TEST_JPEG.stat().st_size,
                "sha256": exam["examination_record"]["sha256"],
                "examination_id": exam["examination_record"]["examination_id"],
                "result": exam,
            }
            exam_id = storage.save_examination(wrapper, db_path=db_path)
            self.assertEqual(exam_id, wrapper["examination_id"])

            listed = storage.list_examinations(db_path=db_path)
            self.assertEqual(len(listed), 1)
            self.assertFalse(listed[0]["has_notes"])

            self.assertTrue(storage.update_examiner_notes(exam_id, "Saved note", db_path=db_path))
            loaded = storage.get_examination(exam_id, db_path=db_path)
            self.assertIsNotNone(loaded)
            self.assertEqual(loaded["examiner_notes"], "Saved note")

            self.assertTrue(storage.delete_examination(exam_id, db_path=db_path))
            self.assertIsNone(storage.get_examination(exam_id, db_path=db_path))

    def test_compare_and_storage_endpoints(self):
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "api_test.db"
            with mock.patch("src.storage.EXAMINATIONS_DB_PATH", db_path):
                # Compare endpoint
                cmp_res = _run(compare_two_images(
                    file_a=_upload("a.jpeg", TEST_JPEG.read_bytes()),
                    file_b=_upload("b.png", TEST_PNG.read_bytes()),
                ))
                self.assertIn("metrics", cmp_res)
                self.assertIn("visualizations", cmp_res)

                # Seed storage and test list/get/patch/delete handlers
                exam = analyze_file(str(TEST_JPEG))
                wrapper = {
                    "filename": "test.jpeg",
                    "size_bytes": TEST_JPEG.stat().st_size,
                    "sha256": exam["examination_record"]["sha256"],
                    "examination_id": exam["examination_record"]["examination_id"],
                    "result": exam,
                }
                exam_id = storage.save_examination(wrapper, db_path=db_path)

                listed = _run(api_list_examinations())
                self.assertEqual(listed["count"], 1)

                fetched = _run(api_get_examination(exam_id))
                self.assertEqual(fetched["examination_id"], exam_id)

                patched = _run(api_update_notes(exam_id, {"examiner_notes": "API note"}))
                self.assertTrue(patched["saved"])

                deleted = _run(api_delete_examination(exam_id))
                self.assertTrue(deleted["deleted"])


class TestLauncherAndBenchmark(unittest.TestCase):

    def test_launcher_dependency_check(self):
        self.assertEqual(check_dependencies(), [])


if __name__ == "__main__":
    unittest.main()
