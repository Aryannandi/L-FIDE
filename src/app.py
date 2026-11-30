import logging
import tempfile
import warnings
from pathlib import Path

from fastapi import FastAPI, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from PIL import Image, UnidentifiedImageError
from starlette.concurrency import run_in_threadpool

from src.config import (
    APP_VERSION,
    ELA_QUALITY,
    MAX_IMAGE_PIXELS,
    MAX_UPLOAD_SIZE,
    MAX_UPLOAD_SIZE_MB,
)
from src.engine import analyze_file
from src.report import build_examination_pdf


logger = logging.getLogger(__name__)

BASE_DIR = Path(__file__).resolve().parent.parent
TEMP_DIR = BASE_DIR / "temp"

CHUNK_SIZE = 1024 * 1024  # 1 MB

# Pillow decompression-bomb protection
Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

IMAGE_FORMATS = {
    ".jpg": "JPEG",
    ".jpeg": "JPEG",
    ".png": "PNG",
    ".bmp": "BMP",
    ".tif": "TIFF",
    ".tiff": "TIFF",
    ".webp": "WEBP",
}

SUPPORTED_EXTENSIONS = set(IMAGE_FORMATS) | {
    ".pdf",
    ".mp4",
    ".avi",
    ".mov",
    ".mkv",
}


app = FastAPI(
    title="L-FDIE",
    description=(
        "Lightweight Forensic Document & Image Examination Engine. "
        "Measurements and experimental indicators only; never proof "
        "of authenticity or forgery. Scope is NOT_DETERMINED."
    ),
    version=APP_VERSION,
)


def _normalize_ela_quality(ela_quality) -> int:
    """Validate 1 <= ela_quality <= 100; HTTP 400 otherwise."""
    quality = ela_quality

    # When called directly (not through FastAPI), an unset argument is a
    # `Form(...)` sentinel; fall back to its default.
    if not isinstance(quality, int) or isinstance(quality, bool):
        candidate = getattr(quality, "default", None)
        if isinstance(candidate, int) and not isinstance(candidate, bool):
            quality = candidate
        else:
            try:
                quality = int(quality)
            except (TypeError, ValueError):
                raise HTTPException(
                    status_code=400,
                    detail="ela_quality must be an integer between 1 and 100.",
                )

    if quality < 1 or quality > 100:
        raise HTTPException(
            status_code=400,
            detail="ela_quality must be between 1 and 100.",
        )

    return quality


def validate_uploaded_file(path: Path, suffix: str) -> None:
    """Check that the uploaded content matches its file type."""

    if suffix in IMAGE_FORMATS:
        try:
            with warnings.catch_warnings():
                # Promote Pillow decompression-bomb warnings to errors
                warnings.simplefilter("error", Image.DecompressionBombWarning)

                with Image.open(path) as image:
                    actual_format = image.format
                    width, height = image.size

                    if width * height > MAX_IMAGE_PIXELS:
                        raise HTTPException(
                            status_code=413,
                            detail=(
                                "Image exceeds the maximum pixel limit "
                                f"({MAX_IMAGE_PIXELS} pixels)."
                            ),
                        )

                    image.verify()

        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise HTTPException(
                status_code=413,
                detail=(
                    "Image exceeds the maximum pixel limit "
                    f"({MAX_IMAGE_PIXELS} pixels); decompression bomb "
                    "protection rejected the upload."
                ),
            )

        except (UnidentifiedImageError, OSError, ValueError):
            raise HTTPException(
                status_code=400,
                detail="The uploaded image is invalid or corrupted.",
            )

        expected_format = IMAGE_FORMATS[suffix]

        if actual_format != expected_format:
            raise HTTPException(
                status_code=400,
                detail=(
                    f"File extension does not match image content. "
                    f"Expected {expected_format}."
                ),
            )

    elif suffix == ".pdf":
        with path.open("rb") as uploaded_file:
            header = uploaded_file.read(1024)

        if b"%PDF-" not in header:
            raise HTTPException(
                status_code=400,
                detail="The uploaded file is not a valid PDF input.",
            )


@app.get("/")
def root():
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/health")
@app.get("/api/v1/health")
def health_check():
    return {"status": "healthy", "version": APP_VERSION}


@app.post("/analyze")
@app.post("/api/v1/analyze")
async def analyze(
    file: UploadFile = File(...),
    ela_quality: int = Form(ELA_QUALITY),
):
    temp_path = None

    try:
        # Use only the basename supplied by the client.
        supplied_name = (file.filename or "").replace("\\", "/")
        filename = supplied_name.rsplit("/", 1)[-1]

        if not filename:
            raise HTTPException(
                status_code=400,
                detail="Uploaded file has no valid filename.",
            )

        suffix = Path(filename).suffix.lower()

        if suffix not in SUPPORTED_EXTENSIONS:
            raise HTTPException(
                status_code=415,
                detail="This file extension is not supported.",
            )

        quality = _normalize_ela_quality(ela_quality)

        TEMP_DIR.mkdir(parents=True, exist_ok=True)

        # Generate a unique temporary name; never use the
        # client-supplied name as a filesystem path.
        with tempfile.NamedTemporaryFile(
            mode="wb",
            suffix=suffix,
            prefix="lfdie_",
            dir=TEMP_DIR,
            delete=False,
        ) as temp_file:
            temp_path = Path(temp_file.name)
            total_bytes = 0

            while True:
                chunk = await file.read(CHUNK_SIZE)

                if not chunk:
                    break

                total_bytes += len(chunk)

                if total_bytes > MAX_UPLOAD_SIZE:
                    raise HTTPException(
                        status_code=413,
                        detail=(
                            f"Upload exceeds the {MAX_UPLOAD_SIZE_MB} MB limit."
                        ),
                    )

                temp_file.write(chunk)

        if total_bytes == 0:
            raise HTTPException(
                status_code=400,
                detail="The uploaded file is empty.",
            )

        validate_uploaded_file(temp_path, suffix)

        # Analysis can be CPU-intensive, so run it outside
        # the asynchronous event loop.
        try:
            result = await run_in_threadpool(
                analyze_file,
                str(temp_path),
                ela_quality=quality,
                original_filename=filename,
            )
        except (Image.DecompressionBombError, Image.DecompressionBombWarning):
            raise HTTPException(
                status_code=413,
                detail=(
                    "Image exceeds the maximum pixel limit "
                    f"({MAX_IMAGE_PIXELS} pixels); decompression bomb "
                    "protection rejected the upload."
                ),
            )

        examination_record = result.get("examination_record", {})
        if not isinstance(examination_record, dict):
            examination_record = {}

        return {
            "filename": filename,
            "size_bytes": examination_record.get("size_bytes", total_bytes),
            "sha256": examination_record.get("sha256"),
            "examination_id": examination_record.get("examination_id"),
            "result": result,
        }

    except HTTPException:
        # Preserve intentional HTTP status codes such as 400,
        # 413 and 415 instead of converting them to HTTP 500.
        raise

    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(
            status_code=413,
            detail=(
                "Image exceeds the maximum pixel limit "
                f"({MAX_IMAGE_PIXELS} pixels)."
            ),
        )

    except Exception:
        logger.exception("Unexpected error during file analysis")

        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during analysis.",
        )

    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                logger.exception("Failed to remove temporary upload")

        await file.close()


# ---------------------------------------------------------------------------
# PDF export
# ---------------------------------------------------------------------------

# Top-level fields merged into an unwrapped examination.
EXAM_WRAPPER_KEYS = ("filename", "size_bytes", "sha256", "examination_id")


def _merge_wrapper_into_record(record: dict, examination: dict) -> None:
    """Backfill record fields from /analyze wrapper keys when missing."""

    field_map = {
        "examination_id": "examination_id",
        "sha256": "sha256",
        "size_bytes": "size_bytes",
        "filename": "original_filename",
    }
    for src_key, dest_key in field_map.items():
        value = examination.get(src_key)
        if value is not None and record.get(dest_key) is None:
            record[dest_key] = value


def _unwrap_examination(examination: dict) -> dict:
    """Unwrap a /analyze response wrapper into a raw examination dict.

    If `examination` contains a nested `"result"` dict (the `/analyze`
    HTTP response shape), return that result with top-level `filename`,
    `size_bytes`, `sha256` and `examination_id` merged in cleanly.
    Raw `analyze_file` output is returned unchanged.
    """

    result = examination.get("result")
    if isinstance(result, dict):
        merged = dict(result)
        for key in EXAM_WRAPPER_KEYS:
            value = examination.get(key)
            if value is not None:
                merged[key] = value
        record = merged.get("examination_record")
        if isinstance(record, dict):
            record = dict(record)
            _merge_wrapper_into_record(record, examination)
            merged["examination_record"] = record
        return merged
    return examination


def _exam_id(exam_data: dict) -> str:
    """Resolve a safe examination id for the report filename."""

    record = exam_data.get("examination_record")
    record = record if isinstance(record, dict) else {}
    exam_id = (
        exam_data.get("examination_id")
        or record.get("examination_id")
        or "unknown"
    )
    exam_id = str(exam_id).replace('"', "").replace("\r", "").replace("\n", "")
    return exam_id or "unknown"


@app.post("/export/pdf")
@app.post("/api/v1/export/pdf")
async def export_pdf(payload: dict):
    """
    Generate a PDF forensic examination report.

    Body: {"examination": <analyze response dict>, "examiner_notes": <optional str>}
    """

    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Examination payload is required.",
        )

    examination = payload.get("examination")
    if not isinstance(examination, dict) or not examination:
        raise HTTPException(
            status_code=400,
            detail="Examination payload is required.",
        )

    examiner_notes = payload.get("examiner_notes")

    # Unwrap `/analyze` wrappers; merge identity fields cleanly.
    exam_data = _unwrap_examination(examination)

    # PDF rendering is CPU-bound; run it outside the event loop.
    pdf_bytes = await run_in_threadpool(
        build_examination_pdf,
        exam_data,
        examiner_notes,
    )

    exam_id = _exam_id(exam_data)

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="lfdie-report-{exam_id}.pdf"'
            )
        },
    )


app.mount(
    "/",
    StaticFiles(directory=BASE_DIR / "static", html=True),
    name="static",
)
