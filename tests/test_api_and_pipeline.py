"""Tier-1 pipeline + API tests (stdlib unittest; no pytest/httpx)."""

import asyncio
import hashlib
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from starlette.datastructures import UploadFile

from src.app import TEMP_DIR, analyze, export_pdf, health_check
from src.engine import PROCESSOR_NAMES as ENGINE_PROCESSORS, analyze_file
from src.processors.metadata import (
    compute_sha256,
    extract_image_metadata,
    extract_pdf_metadata,
)


REPO_ROOT = Path(__file__).resolve().parent.parent
INPUTS = Path(__file__).resolve().parent / "inputs"
try:
    from tests.fixtures import ensure_inputs
except ModuleNotFoundError:  # direct execution from inside tests/
    from fixtures import ensure_inputs

ensure_inputs()


TEST_JPG = INPUTS / "test.jpg"
TEST_PNG = INPUTS / "test.png"
TEST_WEBP = INPUTS / "test.webp"
TEST_JPEG = INPUTS / "test.jpeg"
TEST_PDF = INPUTS / "test.pdf"

PROCESSOR_NAMES = set(ENGINE_PROCESSORS)


def _run(coro):
    return asyncio.run(coro)


def _upload(filename: str, data: bytes) -> UploadFile:
    return UploadFile(filename=filename, file=io.BytesIO(data))


def _temp_leftovers() -> set[str]:
    if not TEMP_DIR.exists():
        return set()
    return {p.name for p in TEMP_DIR.iterdir() if p.name.startswith("lfdie_")}


# ---------------------------------------------------------------------------
# Identity: SHA-256
# ---------------------------------------------------------------------------

class TestComputeSha256(unittest.TestCase):

    def test_known_vector(self):
        with tempfile.NamedTemporaryFile("wb", suffix=".bin", delete=False) as tmp:
            tmp.write(b"abc")
            tmp_path = tmp.name
        try:
            self.assertEqual(
                compute_sha256(tmp_path),
                hashlib.sha256(b"abc").hexdigest(),
            )
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_lowercase_hex_64(self):
        digest = compute_sha256(str(TEST_PNG))
        self.assertEqual(len(digest), 64)
        self.assertEqual(digest, digest.lower())
        int(digest, 16)  # valid hex

    def test_streams_and_does_not_modify_original(self):
        with tempfile.NamedTemporaryFile("wb", suffix=".bin", delete=False) as tmp:
            payload = (b"0123456789abcdef" * 8192) + b"tail"  # > 64KB
            tmp.write(payload)
            tmp_path = tmp.name
        try:
            before = Path(tmp_path).read_bytes()
            digest = compute_sha256(tmp_path)
            self.assertEqual(digest, hashlib.sha256(payload).hexdigest())
            self.assertEqual(Path(tmp_path).read_bytes(), before)  # unmodified
        finally:
            Path(tmp_path).unlink(missing_ok=True)

    def test_matches_file_content(self):
        raw = TEST_JPEG.read_bytes()
        self.assertEqual(compute_sha256(str(TEST_JPEG)), hashlib.sha256(raw).hexdigest())


# ---------------------------------------------------------------------------
# Metadata
# ---------------------------------------------------------------------------

class TestExtractImageMetadata(unittest.TestCase):

    def test_image_metadata_schema(self):
        for path in (TEST_JPG, TEST_PNG, TEST_JPEG, TEST_WEBP):
            with self.subTest(path=path.name):
                meta = extract_image_metadata(str(path))
                info = meta["image_info"]
                self.assertIn("detected_format", info)
                self.assertIsInstance(info["width"], int)
                self.assertIsInstance(info["height"], int)
                self.assertIn("color_mode", info)
                self.assertIn("bit_depth", info)
                self.assertIn("has_alpha", info)
                self.assertIn("orientation", info)
                self.assertIn("icc_profile_present", info)
                self.assertIn("icc_profile_description", info)
                self.assertIsInstance(info["has_alpha"], bool)
                self.assertIsInstance(info["icc_profile_present"], bool)
                for field in (
                    "make", "model", "lens_model", "datetime_original",
                    "datetime_digitized", "datetime", "software", "exposure_time",
                    "f_number", "iso", "focal_length", "flash", "gps_present",
                    "thumbnail_present",
                ):
                    self.assertIn(field, meta, field)
                self.assertIsInstance(meta["gps_present"], bool)
                self.assertIsInstance(meta["thumbnail_present"], bool)
                self.assertIsInstance(meta["png_text_chunks"], dict)
                self.assertIsInstance(meta["xmp_present"], bool)
                self.assertIsInstance(meta["iptc_present"], bool)
                self.assertIn("jpeg_comment", meta)
                self.assertIsInstance(meta["present_fields"], list)
                self.assertIsInstance(meta["missing_fields"], list)
                self.assertTrue(meta["caveats"])
                json.dumps(meta)

    def test_caveats_language(self):
        meta = extract_image_metadata(str(TEST_PNG))
        joined = " ".join(meta["caveats"]).lower()
        self.assertIn("does not prove manipulation", joined)
        self.assertIn("timezone", joined)

    def test_png_text_chunks(self):
        meta = extract_image_metadata(str(TEST_PNG))
        self.assertIn("Comment", meta["png_text_chunks"])


class TestExtractPdfMetadata(unittest.TestCase):

    def test_pdf_metadata_schema(self):
        meta = extract_pdf_metadata(str(TEST_PDF))
        for field in (
            "title", "author", "subject", "creator", "producer",
            "creation_date", "modification_date", "pdf_version",
            "page_count", "is_encrypted", "embedded_file_count",
            "has_signatures", "embedded_fonts", "caveats",
        ):
            self.assertIn(field, meta, field)
        self.assertGreaterEqual(meta["page_count"], 1)
        self.assertIsInstance(meta["is_encrypted"], bool)
        self.assertIsInstance(meta["has_signatures"], bool)
        self.assertIsInstance(meta["embedded_fonts"], list)
        self.assertLessEqual(len(meta["embedded_fonts"]), 50)
        self.assertEqual(meta["embedded_fonts"], sorted(meta["embedded_fonts"]))
        self.assertTrue(meta["pdf_version"])
        self.assertTrue(meta["caveats"])
        json.dumps(meta)


# ---------------------------------------------------------------------------
# analyze_file pipeline
# ---------------------------------------------------------------------------

class TestAnalyzeFilePipeline(unittest.TestCase):

    def test_analyze_file_across_formats(self):
        cases = [
            (TEST_JPG, "image"),
            (TEST_PNG, "image"),
            (TEST_WEBP, "image"),
            (TEST_PDF, "document"),
        ]
        for path, file_type in cases:
            with self.subTest(path=path.name):
                result = analyze_file(str(path))
                for key in ("file_type", "format", "analysis", "status", "limitations"):
                    self.assertIn(key, result)
                self.assertEqual(result["file_type"], file_type)
                self.assertEqual(result["status"], "analysis_complete")

                expected_sha = compute_sha256(str(path))
                record = result["examination_record"]
                self.assertEqual(record["sha256"], expected_sha)

                self.assertIn("examination_record", result)
                self.assertEqual(len(record["examination_id"]), 36)  # UUID4
                self.assertIn("timestamp_utc", record)
                self.assertEqual(record["software_version"], "1.1.0")
                self.assertEqual(record["size_bytes"], path.stat().st_size)
                self.assertEqual(record["original_filename"], path.name)
                params = record["parameters"]
                self.assertIn("ela_quality", params)
                self.assertIn("max_pdf_pages", params)
                self.assertIn("max_image_pixels", params)
                status = record["processor_status"]
                self.assertEqual(set(status.keys()), PROCESSOR_NAMES)
                for info in status.values():
                    self.assertIn(info["status"], {"succeeded", "failed", "skipped"})
                    self.assertIsInstance(info["duration_ms"], float)
                    self.assertIn("error", info)

                self.assertIn("metadata", result["analysis"])
                self.assertTrue(result["analysis"]["metadata"])
                json.dumps(result)

    def test_image_info_for_all_image_formats(self):
        for path in (TEST_JPG, TEST_PNG, TEST_WEBP, TEST_JPEG):
            with self.subTest(path=path.name):
                result = analyze_file(str(path))
                info = result["analysis"]["image_info"]
                self.assertIsNotNone(info["width"])
                self.assertIsNotNone(info["height"])
                self.assertGreater(info["width"], 0)
                self.assertGreater(info["height"], 0)
                self.assertIn("color_mode", info)
                self.assertIn("bit_depth", info)
                self.assertIn("has_alpha", info)

    def test_ela_output_json_safe_and_base64(self):
        # ELA runs only for JPEG; output is JSON-safe + base64.
        for path in (TEST_JPG, TEST_JPEG):
            with self.subTest(path=path.name):
                result = analyze_file(str(path))
                ela = result["analysis"]["ela"]
                self.assertNotIn("ela_map", ela)
                self.assertTrue(ela["ela_image_base64"].startswith("data:image/png;base64,"))
                self.assertIn("quality", ela)
                self.assertIn("visualization_width", ela)
                self.assertIn("visualization_height", ela)
                json.dumps(ela)

        # PNG/WEBP skip ELA by design.
        for path in (TEST_PNG, TEST_WEBP):
            with self.subTest(path=path.name):
                result = analyze_file(str(path))
                processor_status = result["examination_record"]["processor_status"]
                self.assertEqual(processor_status["ela"]["status"], "skipped")

    def test_ela_quality_parameter(self):
        result = analyze_file(str(TEST_JPEG), ela_quality=72)
        self.assertEqual(result["analysis"]["ela"]["quality"], 72)
        self.assertEqual(result["examination_record"]["parameters"]["ela_quality"], 72)

    def test_original_filename(self):
        result = analyze_file(str(TEST_JPEG), original_filename="client-name.JPG")
        self.assertEqual(result["examination_record"]["original_filename"], "client-name.JPG")

    def test_pdf_metadata_and_structure(self):
        result = analyze_file(str(TEST_PDF))
        analysis = result["analysis"]
        self.assertIn("metadata", analysis)
        self.assertIn("total_pages", analysis)
        self.assertIn("pages_analyzed", analysis)
        self.assertIn("truncated", analysis)
        self.assertIn("document_consistency", analysis)
        json.dumps(result)

    def test_original_file_unmodified(self):
        before = TEST_JPEG.read_bytes()
        analyze_file(str(TEST_JPEG))
        self.assertEqual(TEST_JPEG.read_bytes(), before)


class TestProcessorIsolation(unittest.TestCase):

    def test_single_processor_failure_does_not_crash(self):
        with mock.patch("src.engine.analyze_ela", side_effect=RuntimeError("boom ELA")):
            result = analyze_file(str(TEST_JPEG))

        self.assertEqual(result["status"], "analysis_complete")
        status = result["examination_record"]["processor_status"]

        failed = status["ela"]
        self.assertEqual(failed["status"], "failed")
        self.assertIn("boom ELA", failed["error"])
        self.assertIsInstance(failed["duration_ms"], float)

        self.assertEqual(status["metadata"]["status"], "succeeded")
        self.assertEqual(status["entropy"]["status"], "succeeded")
        self.assertEqual(status["spatial"]["status"], "succeeded")
        self.assertEqual(status["jpeg_compression"]["status"], "succeeded")
        self.assertEqual(status["pdf"]["status"], "skipped")
        json.dumps(result)

    def test_metadata_failure_isolated(self):
        with mock.patch("src.engine.extract_image_metadata", side_effect=ValueError("corrupt EXIF")):
            result = analyze_file(str(TEST_JPEG))
        status = result["examination_record"]["processor_status"]
        self.assertEqual(status["metadata"]["status"], "failed")
        self.assertEqual(status["entropy"]["status"], "succeeded")
        self.assertEqual(status["ela"]["status"], "succeeded")
        json.dumps(result)

    def test_jpeg_compression_failure_isolated(self):
        with mock.patch("src.engine.analyze_jpeg_compression", side_effect=ValueError("no quantization tables")):
            result = analyze_file(str(TEST_JPEG))
        status = result["examination_record"]["processor_status"]
        self.assertEqual(status["jpeg_compression"]["status"], "failed")
        self.assertIn("quantization", status["jpeg_compression"]["error"])
        self.assertEqual(status["ela"]["status"], "succeeded")
        self.assertEqual(result["status"], "analysis_complete")

    def test_pdf_failure_isolated(self):
        with mock.patch("src.engine.analyze_pdf", side_effect=RuntimeError("bad pdf")):
            result = analyze_file(str(TEST_PDF))
        status = result["examination_record"]["processor_status"]
        self.assertEqual(status["pdf"]["status"], "failed")
        self.assertEqual(status["metadata"]["status"], "succeeded")
        self.assertEqual(result["status"], "analysis_complete")


# ---------------------------------------------------------------------------
# API handlers
# ---------------------------------------------------------------------------

class TestApiHandlers(unittest.TestCase):

    def test_health_check(self):
        result = health_check()
        self.assertEqual(result["status"], "healthy")

    def test_analyze_valid_jpeg(self):
        data = TEST_JPEG.read_bytes()
        response = _run(analyze(file=_upload("test.jpeg", data), ela_quality=90))
        self.assertEqual(response["filename"], "test.jpeg")
        self.assertEqual(response["size_bytes"], len(data))
        self.assertEqual(response["result"]["format"], "JPEG")
        self.assertEqual(response["result"]["examination_record"]["original_filename"], "test.jpeg")
        json.dumps(response)

    def test_analyze_valid_png(self):
        data = TEST_PNG.read_bytes()
        response = _run(analyze(file=_upload("test.png", data), ela_quality=90))
        self.assertEqual(response["result"]["format"], "PNG")
        self.assertIn("image_info", response["result"]["analysis"])
        json.dumps(response)

    def test_analyze_valid_pdf(self):
        data = TEST_PDF.read_bytes()
        response = _run(analyze(file=_upload("test.pdf", data), ela_quality=90))
        self.assertEqual(response["result"]["format"], "PDF")
        self.assertIn("metadata", response["result"]["analysis"])
        json.dumps(response)

    def test_invalid_extension_415(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(analyze(file=_upload("evil.exe", b"MZ\x90\x00"), ela_quality=90))
        self.assertEqual(ctx.exception.status_code, 415)

    def test_empty_upload_400(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(analyze(file=_upload("test.png", b""), ela_quality=90))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_mismatched_but_valid_extension_accepted(self):
        # PNG content with a `.jpg` extension: accepted, real pipeline used.
        png_data = TEST_PNG.read_bytes()
        response = _run(analyze(file=_upload("fake.jpg", png_data), ela_quality=90))
        self.assertEqual(response["filename"], "fake.jpg")  # original name kept
        self.assertEqual(response["result"]["format"], "PNG")
        self.assertEqual(response["result"]["file_type"], "image")
        self.assertEqual(response["result"]["status"], "analysis_complete")
        self.assertEqual(
            response["result"]["examination_record"]["original_filename"], "fake.jpg"
        )
        self.assertEqual(response["result"]["examination_record"]["detected_format"], "PNG")
        # Non-JPEG pipeline: JPEG-only processors skipped.
        status = response["result"]["examination_record"]["processor_status"]
        self.assertEqual(status["ela"]["status"], "skipped")
        self.assertEqual(status["jpeg_compression"]["status"], "skipped")
        self.assertEqual(status["dct_localization"]["status"], "skipped")
        json.dumps(response)

    def test_webp_content_with_jpg_extension_accepted(self):
        webp_data = TEST_WEBP.read_bytes()
        response = _run(analyze(file=_upload("fake.jpg", webp_data), ela_quality=90))
        self.assertEqual(response["result"]["format"], "WEBP")
        self.assertEqual(response["result"]["status"], "analysis_complete")
        status = response["result"]["examination_record"]["processor_status"]
        self.assertEqual(status["ela"]["status"], "skipped")

    def test_jpeg_content_with_png_extension_accepted(self):
        # Mismatch in the other direction runs the JPEG pipeline.
        jpeg_data = TEST_JPEG.read_bytes()
        response = _run(analyze(file=_upload("fake.png", jpeg_data), ela_quality=90))
        self.assertEqual(response["result"]["format"], "JPEG")
        self.assertEqual(response["result"]["status"], "analysis_complete")
        status = response["result"]["examination_record"]["processor_status"]
        self.assertEqual(status["ela"]["status"], "succeeded")
        self.assertEqual(status["jpeg_compression"]["status"], "succeeded")

    def test_unsupported_image_format_400(self):
        # Valid image, but format outside JPEG/PNG/BMP/TIFF/WEBP.
        from PIL import Image
        from fastapi import HTTPException
        buf = io.BytesIO()
        Image.new("P", (8, 8)).save(buf, format="GIF")
        with self.assertRaises(HTTPException) as ctx:
            _run(analyze(file=_upload("fake.jpg", buf.getvalue()), ela_quality=90))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_invalid_pdf_still_400(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(analyze(file=_upload("fake.pdf", b"not a real pdf"), ela_quality=90))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_corrupt_image_400(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(analyze(file=_upload("broken.png", b"\x89PNG\r\n\x1a\nnot-really-png"), ela_quality=90))
        self.assertEqual(ctx.exception.status_code, 400)

    def test_ela_quality_validation_400(self):
        from fastapi import HTTPException
        data = TEST_JPEG.read_bytes()
        for bad in (0, 101, -5):
            with self.subTest(bad=bad):
                with self.assertRaises(HTTPException) as ctx:
                    _run(analyze(file=_upload("test.jpeg", data), ela_quality=bad))
                self.assertEqual(ctx.exception.status_code, 400)

    def test_ela_quality_accepted(self):
        data = TEST_JPEG.read_bytes()
        response = _run(analyze(file=_upload("test.jpeg", data), ela_quality=50))
        self.assertEqual(response["result"]["analysis"]["ela"]["quality"], 50)

    def test_temp_cleanup_after_success_and_failure(self):
        from fastapi import HTTPException

        before = _temp_leftovers()
        data = TEST_JPEG.read_bytes()
        _run(analyze(file=_upload("test.jpeg", data), ela_quality=90))
        self.assertEqual(_temp_leftovers(), before)

        with self.assertRaises(HTTPException):
            _run(analyze(file=_upload("bad.png", b"not a real png"), ela_quality=90))
        self.assertEqual(_temp_leftovers(), before)

        with self.assertRaises(HTTPException):
            _run(analyze(file=_upload("x.exe", b"nope"), ela_quality=90))
        self.assertEqual(_temp_leftovers(), before)

    def test_export_pdf(self):
        # 1) raw analyze_file output
        examination = analyze_file(str(TEST_JPEG))
        payload = {"examination": examination, "examiner_notes": "Reviewed by examiner.\nNo findings."}

        response = _run(export_pdf(payload))

        self.assertEqual(response.media_type, "application/pdf")
        disposition = response.headers.get("content-disposition", "")
        self.assertIn("attachment", disposition)
        exam_id = examination["examination_record"]["examination_id"]
        self.assertIn("lfdie-report-" + exam_id + ".pdf", disposition)

        body = bytes(response.body)
        self.assertTrue(body.startswith(b"%PDF-"), body[:16])
        self.assertGreater(len(body), 500)

        # 2) full /analyze HTTP response wrapper (nested "result")
        data = TEST_JPEG.read_bytes()
        wrapper = _run(analyze(file=_upload("test.jpeg", data), ela_quality=90))
        self.assertIn("result", wrapper)  # sanity: wrapper shape
        wrapped_response = _run(export_pdf({
            "examination": wrapper,
            "examiner_notes": "Reviewed by examiner.\nNo findings.",
        }))

        self.assertEqual(wrapped_response.media_type, "application/pdf")
        wrapped_disposition = wrapped_response.headers.get("content-disposition", "")
        self.assertIn("attachment", wrapped_disposition)
        wrapped_exam_id = wrapper["examination_id"]
        self.assertIn("lfdie-report-" + wrapped_exam_id + ".pdf", wrapped_disposition)

        wrapped_body = bytes(wrapped_response.body)
        self.assertTrue(wrapped_body.startswith(b"%PDF-"), wrapped_body[:16])
        self.assertGreater(len(wrapped_body), 500)

    def test_export_pdf_pdf_document(self):
        examination = analyze_file(str(TEST_PDF))
        response = _run(export_pdf({"examination": examination, "examiner_notes": "PDF review"}))
        body = bytes(response.body)
        self.assertTrue(body.startswith(b"%PDF-"))

    def test_export_pdf_missing_examination_400(self):
        from fastapi import HTTPException
        with self.assertRaises(HTTPException) as ctx:
            _run(export_pdf({"examiner_notes": "no examination"}))
        self.assertEqual(ctx.exception.status_code, 400)


if __name__ == "__main__":
    unittest.main()
