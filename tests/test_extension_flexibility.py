"""Extension flexibility + `.tif` support tests.

Covers requirement: images with a supported Pillow-detected format
(JPEG/PNG/BMP/TIFF/WEBP) are accepted even when the filename extension
does not match; corrupted/unidentified images (400), decompression
bombs (413) and invalid PDFs (400) are still rejected; `tif` is
supported alongside `tiff`.
"""

from __future__ import annotations

import asyncio
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from PIL import Image
from starlette.datastructures import UploadFile

from src.app import analyze, compare_two_images, validate_uploaded_file
from src.batch import SUPPORTED_EXTENSIONS as BATCH_EXTENSIONS
from src.batch import discover_files
from src.engine import (
    NON_JPEG_IMAGE_EXTENSIONS,
    SUPPORTED_IMAGE_FORMATS,
    analyze_file,
)


INPUTS = Path(__file__).resolve().parent / "inputs"
try:
    from tests.fixtures import ensure_inputs
except ModuleNotFoundError:  # direct execution from inside tests/
    from fixtures import ensure_inputs

ensure_inputs()

TEST_JPEG = INPUTS / "test.jpeg"
TEST_PNG = INPUTS / "test.png"
TEST_WEBP = INPUTS / "test.webp"
TEST_PDF = INPUTS / "test.pdf"


def _run(coro):
    return asyncio.run(coro)


def _upload(filename: str, data: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(data))


def _image_bytes(fmt: str, size=(16, 16), color=(120, 30, 200)) -> bytes:
    buf = io.BytesIO()
    mode = "RGB"
    Image.new(mode, size, color).save(buf, format=fmt)
    return buf.getvalue()


def _write_tiff(path: Path) -> Path:
    Image.new("RGB", (16, 16), (10, 200, 90)).save(path, format="TIFF")
    return path


# ---------------------------------------------------------------------------
# validate_uploaded_file: detected format wins over filename extension
# ---------------------------------------------------------------------------

class TestValidateUploadedFileFlexible(unittest.TestCase):

    def test_png_named_jpg_returns_png_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "fake.jpg"
            p.write_bytes(TEST_PNG.read_bytes())
            self.assertEqual(validate_uploaded_file(p, ".jpg"), ".png")

    def test_webp_named_jpg_returns_webp_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "fake.jpg"
            p.write_bytes(TEST_WEBP.read_bytes())
            self.assertEqual(validate_uploaded_file(p, ".jpg"), ".webp")

    def test_jpeg_named_png_returns_jpg_suffix(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "fake.png"
            p.write_bytes(TEST_JPEG.read_bytes())
            self.assertEqual(validate_uploaded_file(p, ".png"), ".jpg")

    def test_matching_extension_kept(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "real.png"
            p.write_bytes(TEST_PNG.read_bytes())
            self.assertEqual(validate_uploaded_file(p, ".png"), ".png")

    def test_tif_named_tif(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_tiff(Path(tmp) / "scan.tif")
            self.assertEqual(validate_uploaded_file(p, ".tif"), ".tif")

    def test_tiff_named_tiff(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_tiff(Path(tmp) / "scan.tiff")
            self.assertEqual(validate_uploaded_file(p, ".tiff"), ".tiff")

    def test_tif_content_with_wrong_supported_extension(self):
        # TIFF content named `.jpg`: accepted; canonical `.tiff` returned.
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_tiff(Path(tmp) / "scan.jpg")
            self.assertEqual(validate_uploaded_file(p, ".jpg"), ".tiff")

    def test_bmp_supported(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "x.bmp"
            p.write_bytes(_image_bytes("BMP"))
            self.assertEqual(validate_uploaded_file(p, ".bmp"), ".bmp")

    def test_corrupted_image_400(self):
        from fastapi import HTTPException
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "broken.jpg"
            p.write_bytes(b"\xff\xd8\xff\xe0not-really-jpeg")
            with self.assertRaises(HTTPException) as ctx:
                validate_uploaded_file(p, ".jpg")
            self.assertEqual(ctx.exception.status_code, 400)

    def test_unidentified_image_400(self):
        from fastapi import HTTPException
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "nope.png"
            p.write_bytes(b"this is not an image at all")
            with self.assertRaises(HTTPException) as ctx:
                validate_uploaded_file(p, ".png")
            self.assertEqual(ctx.exception.status_code, 400)

    def test_unsupported_image_format_400(self):
        # Valid GIF image, but GIF is not in JPEG/PNG/BMP/TIFF/WEBP.
        from fastapi import HTTPException
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "anim.jpg"
            p.write_bytes(_image_bytes("GIF"))
            with self.assertRaises(HTTPException) as ctx:
                validate_uploaded_file(p, ".jpg")
            self.assertEqual(ctx.exception.status_code, 400)

    def test_decompression_bomb_413(self):
        from fastapi import HTTPException
        from src import app as app_module

        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "bomb.png"
            p.write_bytes(_image_bytes("PNG", size=(16, 16)))
            # Force the pixel-limit branch without a giant file.
            with mock.patch.object(app_module, "MAX_IMAGE_PIXELS", 4):
                with self.assertRaises(HTTPException) as ctx:
                    validate_uploaded_file(p, ".png")
            self.assertEqual(ctx.exception.status_code, 413)

    def test_invalid_pdf_400(self):
        from fastapi import HTTPException
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "fake.pdf"
            p.write_bytes(b"%not-a-pdf" + b"0" * 2000)
            with self.assertRaises(HTTPException) as ctx:
                validate_uploaded_file(p, ".pdf")
            self.assertEqual(ctx.exception.status_code, 400)

    def test_valid_pdf_ok(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "ok.pdf"
            p.write_bytes(TEST_PDF.read_bytes())
            self.assertEqual(validate_uploaded_file(p, ".pdf"), ".pdf")


# ---------------------------------------------------------------------------
# /analyze end-to-end with mismatched-but-valid extensions
# ---------------------------------------------------------------------------

class TestAnalyzeMismatchedExtensions(unittest.TestCase):

    def test_png_content_with_jpg_extension(self):
        data = TEST_PNG.read_bytes()
        resp = _run(analyze(file=_upload("fake.jpg", data), ela_quality=90))
        self.assertEqual(resp["result"]["format"], "PNG")
        self.assertEqual(resp["result"]["status"], "analysis_complete")
        self.assertEqual(resp["filename"], "fake.jpg")
        self.assertEqual(resp["size_bytes"], len(data))
        # PNG named .jpg runs NON-JPEG pipeline
        status = resp["result"]["examination_record"]["processor_status"]
        self.assertEqual(status["ela"]["status"], "skipped")
        self.assertEqual(status["jpeg_compression"]["status"], "skipped")

    def test_webp_content_with_jpg_extension(self):
        resp = _run(analyze(file=_upload("fake.jpg", TEST_WEBP.read_bytes()), ela_quality=90))
        self.assertEqual(resp["result"]["format"], "WEBP")

    def test_jpeg_content_with_png_extension_runs_jpeg_pipeline(self):
        resp = _run(analyze(file=_upload("fake.png", TEST_JPEG.read_bytes()), ela_quality=90))
        self.assertEqual(resp["result"]["format"], "JPEG")
        status = resp["result"]["examination_record"]["processor_status"]
        self.assertEqual(status["ela"]["status"], "succeeded")

    def test_corrupted_still_400_and_415_still_works(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(analyze(file=_upload("x.jpg", b"garbage bytes"), ela_quality=90))
        self.assertEqual(ctx.exception.status_code, 400)
        with self.assertRaises(HTTPException) as ctx:
            _run(analyze(file=_upload("x.exe", b"MZ"), ela_quality=90))
        self.assertEqual(ctx.exception.status_code, 415)


# ---------------------------------------------------------------------------
# `.tif` support (alongside `.tiff`)
# ---------------------------------------------------------------------------

class TestTifSupport(unittest.TestCase):

    def test_engine_sets_include_tif(self):
        self.assertIn("tif", SUPPORTED_IMAGE_FORMATS)
        self.assertIn("tiff", SUPPORTED_IMAGE_FORMATS)
        self.assertIn("tif", NON_JPEG_IMAGE_EXTENSIONS)
        self.assertIn("tiff", NON_JPEG_IMAGE_EXTENSIONS)

    def test_analyze_file_tif(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_tiff(Path(tmp) / "scan.tif")
            result = analyze_file(str(p))
            self.assertEqual(result["file_type"], "image")
            self.assertEqual(result["status"], "analysis_complete")
            self.assertEqual(result["format"], "TIF")
            status = result["examination_record"]["processor_status"]
            self.assertEqual(status["ela"]["status"], "skipped")
            self.assertEqual(status["jpeg_compression"]["status"], "skipped")
            self.assertGreater(result["analysis"]["image_info"]["width"], 0)

    def test_analyze_file_tiff_still_works(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = _write_tiff(Path(tmp) / "scan.tiff")
            result = analyze_file(str(p))
            self.assertEqual(result["status"], "analysis_complete")
            self.assertEqual(result["format"], "TIFF")

    def test_api_analyze_tif_upload(self):
        data = _image_bytes("TIFF")
        resp = _run(analyze(file=_upload("scan.tif", data), ela_quality=90))
        self.assertEqual(resp["result"]["file_type"], "image")
        self.assertEqual(resp["result"]["status"], "analysis_complete")
        self.assertEqual(resp["result"]["format"], "TIF")

    def test_batch_includes_tif(self):
        self.assertIn(".tif", BATCH_EXTENSIONS)
        self.assertIn(".tiff", BATCH_EXTENSIONS)
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            _write_tiff(d / "a.tif")
            _write_tiff(d / "b.tiff")
            (d / "c.txt").write_bytes(b"nope")
            found = {p.name for p in discover_files(d, limit=None)}
            self.assertIn("a.tif", found)
            self.assertIn("b.tiff", found)
            self.assertNotIn("c.txt", found)

    def test_compare_accepts_tif_and_mismatched(self):
        with tempfile.TemporaryDirectory():
            a = _image_bytes("TIFF")
            b = TEST_PNG.read_bytes()
            resp = _run(compare_two_images(
                file_a=_upload("a.tif", a),
                file_b=_upload("b.jpg", b),  # PNG named .jpg
            ))
            self.assertIn("metrics", resp)
            self.assertIn("visualizations", resp)


# ---------------------------------------------------------------------------
# /compare with mismatched-but-valid extensions
# ---------------------------------------------------------------------------

class TestCompareMismatchedExtensions(unittest.TestCase):

    def test_png_named_jpg_accepted(self):
        resp = _run(compare_two_images(
            file_a=_upload("a.jpg", TEST_PNG.read_bytes()),  # PNG named .jpg
            file_b=_upload("b.png", TEST_PNG.read_bytes()),
        ))
        self.assertIn("metrics", resp)
        self.assertTrue(resp["identical_bytes"])

    def test_webp_named_jpg_accepted(self):
        resp = _run(compare_two_images(
            file_a=_upload("a.jpg", TEST_WEBP.read_bytes()),  # WebP named .jpg
            file_b=_upload("b.webp", TEST_WEBP.read_bytes()),
        ))
        self.assertIn("metrics", resp)

    def test_unsupported_extension_415(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(compare_two_images(
                file_a=_upload("a.pdf", TEST_PDF.read_bytes()),
                file_b=_upload("b.png", TEST_PNG.read_bytes()),
            ))
        self.assertEqual(ctx.exception.status_code, 415)

    def test_corrupted_still_400(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(compare_two_images(
                file_a=_upload("a.jpg", b"garbage"),
                file_b=_upload("b.png", TEST_PNG.read_bytes()),
            ))
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
