# MODULE LOG: src/app.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging
import os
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
from src.logging_config import configure_logging
from src.processors.compare import compare_images
from src.report import build_examination_pdf
from src.storage import (
    delete_examination,
    get_examination,
    list_examinations,
    save_examination,
    update_examiner_notes,
)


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

# Video extensions accepted for upload (analysis pipeline pending in engine).
SUPPORTED_VIDEO_EXTENSIONS = {".mp4", ".avi", ".mov", ".mkv"}

SUPPORTED_EXTENSIONS = set(IMAGE_FORMATS) | {".pdf"} | SUPPORTED_VIDEO_EXTENSIONS

# Pillow `image.format` values accepted for image uploads.
SUPPORTED_PIL_FORMATS = {"JPEG", "PNG", "BMP", "TIFF", "WEBP"}

# Canonical suffix for each supported Pillow format; used when the
# filename extension does not match the actual image content.
PIL_FORMAT_SUFFIX = {
    "JPEG": ".jpg",
    "PNG": ".png",
    "BMP": ".bmp",
    "TIFF": ".tiff",
    "WEBP": ".webp",
}


# Entrypoint: configure stdlib logging (LFDIE_LOG_LEVEL, default INFO).
configure_logging()
logger.info("L-FDIE application module loaded (version=%s)", APP_VERSION)


app = FastAPI(
    title="L-FDIE",
    description=(
        "Lightweight Forensic Document & Image Examination Engine. "
        "Measurements and experimental indicators only; never proof "
        "of authenticity or forgery. Scope is NOT_DETERMINED."
    ),
    version=APP_VERSION,
)


# TRACE: Internal helper: normalize ela quality — entry, exit, duration, and errors are logged.
@log_call(LOG)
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


# TRACE: Validate uploaded file — entry, exit, duration, and errors are logged.
@log_call(LOG)
def validate_uploaded_file(path: Path, suffix: str) -> str:
    """Validate uploaded content; return canonical suffix for `analyze_file`.

    Image uploads are accepted when Pillow detects a supported format
    (JPEG, PNG, BMP, TIFF, WEBP) even if the filename extension does not
    match the actual content -- or is unsupported/missing entirely; the
    returned canonical suffix reflects the detected format so
    `analyze_file` runs the right pipeline (e.g. JPEG vs non-JPEG).
    Corrupted/unidentified images -> HTTP 400; decompression bombs /
    oversized images -> HTTP 413; invalid PDFs -> HTTP 400; anything that
    is neither a supported image, a `.pdf`, nor a supported video ->
    HTTP 415. Filename extension case is irrelevant. PDF inputs require
    a `.pdf` suffix and a `%PDF-` header; video extensions are passed
    through without content checks.
    """

    # Extension case is normalized by callers (`suffix.lower()`); lower
    # here too so direct calls are safe.
    suffix = suffix.lower()

    if suffix in IMAGE_FORMATS:
        return _validate_image_content(path, suffix)

    if suffix == ".pdf":
        _validate_pdf_content(path)
        return suffix

    if suffix in SUPPORTED_VIDEO_EXTENSIONS:
        return suffix

    # Unknown / unsupported extension: accept only if content sniffs as a
    # supported image (mismatched or missing extension must not block it).
    sniffed = _sniff_supported_image_suffix(path)
    if sniffed is not None:
        logger.info(
            "Accepting supported image with unsupported/missing extension; "
            "extension=%s detected=%s", suffix or "none", sniffed,
        )
        return sniffed

    logger.warning("Rejected unsupported upload (415); extension=%s", suffix or "none")
    raise HTTPException(
        status_code=415,
        detail="This file extension is not supported.",
    )


# TRACE: Internal helper: sniff supported image suffix — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _sniff_supported_image_suffix(path: Path) -> str | None:
    """Return canonical suffix if `path` is a supported image, else None.

    Non-images / corrupted content -> None. Decompression bomb / oversize
    -> HTTP 413.
    """

    try:
        with warnings.catch_warnings():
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
        return None

    if actual_format in SUPPORTED_PIL_FORMATS:
        return PIL_FORMAT_SUFFIX[actual_format]
    return None


# TRACE: Internal helper: validate image content — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _validate_image_content(path: Path, suffix: str) -> str:
    """Verify image integrity; return canonical suffix from detected format."""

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
        logger.warning("Rejected corrupted/unidentified image (400)")
        raise HTTPException(
            status_code=400,
            detail="The uploaded image is invalid or corrupted.",
        )

    if actual_format not in SUPPORTED_PIL_FORMATS:
        logger.warning("Rejected unsupported image format (400); format=%s", actual_format or "unknown")
        raise HTTPException(
            status_code=400,
            detail=(
                f"Unsupported image format: {actual_format or 'unknown'}. "
                f"Supported: {', '.join(sorted(SUPPORTED_PIL_FORMATS))}."
            ),
        )

    # Filename extension need not match content; trust the detected format.
    if IMAGE_FORMATS.get(suffix) == actual_format:
        return suffix
    canonical = PIL_FORMAT_SUFFIX[actual_format]
    logger.info(
        "Filename extension does not match content; using detected format; "
        "extension=%s detected=%s canonical=%s", suffix or "none", actual_format, canonical,
    )
    return canonical


# TRACE: Internal helper: validate pdf content — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _validate_pdf_content(path: Path) -> None:
    """Internal helper: validate pdf content. Logs entry, exit, duration, and errors."""
    with path.open("rb") as uploaded_file:
        header = uploaded_file.read(1024)

    if b"%PDF-" not in header:
        logger.warning("Rejected invalid PDF (400); no %PDF- header")
        raise HTTPException(
            status_code=400,
            detail="The uploaded file is not a valid PDF input.",
        )


# TRACE: Internal helper: move to suffix — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _move_to_suffix(src: Path, new_suffix: str, directory: Path) -> Path:
    """Move `src` to a fresh unique temp path ending in `new_suffix`."""

    fd, name = tempfile.mkstemp(suffix=new_suffix, prefix="lfdie_", dir=str(directory))
    os.close(fd)
    target = Path(name)
    try:
        os.replace(src, target)
    except OSError:
        target.unlink(missing_ok=True)
        raise
    return target


@app.get("/")
# TRACE: Root — entry, exit, duration, and errors are logged.
@log_call(LOG)
def root():
    """Root. Logs entry, exit, duration, and errors."""
    return FileResponse(BASE_DIR / "static" / "index.html")


@app.get("/health")
@app.get("/api/v1/health")
# TRACE: Health check — entry, exit, duration, and errors are logged.
@log_call(LOG)
def health_check():
    """Health check. Logs entry, exit, duration, and errors."""
    return {"status": "healthy", "version": APP_VERSION}


@app.post("/analyze")
@app.post("/api/v1/analyze")
# TRACE: Analyze — entry, exit, duration, and errors are logged.
@log_call(LOG)
async def analyze(
    file: UploadFile = File(...),
    ela_quality: int = Form(ELA_QUALITY),
):
    """Analyze. Logs entry, exit, duration, and errors."""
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

        # No early 415 on filename extension: `validate_uploaded_file`
        # sniffs content and accepts supported images regardless of the
        # (or missing) extension; it raises 415 only for truly
        # unsupported content. Extension case is normalized (`.lower()`).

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

        # Validate content; trust Pillow-detected format over the filename
        # extension and run `analyze_file` on the matching pipeline.
        effective_suffix = validate_uploaded_file(temp_path, suffix)

        if effective_suffix != suffix:
            temp_path = _move_to_suffix(temp_path, effective_suffix, TEMP_DIR)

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

        response_payload = {
            "filename": filename,
            "size_bytes": examination_record.get("size_bytes", total_bytes),
            "sha256": examination_record.get("sha256"),
            "examination_id": examination_record.get("examination_id"),
            "result": result,
        }

        try:
            await run_in_threadpool(save_examination, response_payload)
        except Exception:
            logger.error("Non-fatal failure persisting examination record")

        logger.info(
            "Analysis complete; format=%s file_type=%s size_bytes=%s",
            result.get("format"), result.get("file_type"),
            examination_record.get("size_bytes", total_bytes),
        )
        return response_payload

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
        logger.error("Unexpected error during file analysis")

        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during analysis.",
        )

    finally:
        if temp_path is not None:
            try:
                temp_path.unlink(missing_ok=True)
            except OSError:
                logger.error("Failed to remove temporary upload")

        await file.close()


# ---------------------------------------------------------------------------
# PDF export
# ---------------------------------------------------------------------------

# Top-level fields merged into an unwrapped examination.
EXAM_WRAPPER_KEYS = ("filename", "size_bytes", "sha256", "examination_id")


# TRACE: Internal helper: merge wrapper into record — entry, exit, duration, and errors are logged.
@log_call(LOG)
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


# TRACE: Internal helper: unwrap examination — entry, exit, duration, and errors are logged.
@log_call(LOG)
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


# TRACE: Internal helper: exam id — entry, exit, duration, and errors are logged.
@log_call(LOG)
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
# TRACE: Export pdf — entry, exit, duration, and errors are logged.
@log_call(LOG)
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


# TRACE: Internal helper: save validated image upload — entry, exit, duration, and errors are logged.
@log_call(LOG)
async def _save_validated_image_upload(upload: UploadFile) -> tuple[Path, str]:
    """Internal helper: save validated image upload. Logs entry, exit, duration, and errors."""
    supplied_name = (upload.filename or "").replace("\\", "/")
    filename = supplied_name.rsplit("/", 1)[-1]
    if not filename:
        raise HTTPException(status_code=400, detail="Uploaded file has no valid filename.")
    suffix = Path(filename).suffix.lower()
    if suffix not in IMAGE_FORMATS:
        raise HTTPException(
            status_code=415,
            detail="Image comparison supports JPG, PNG, BMP, TIFF, and WebP files.",
        )

    TEMP_DIR.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="wb", suffix=suffix, prefix="lfdie_cmp_", dir=TEMP_DIR, delete=False
    ) as tmp:
        tmp_path = Path(tmp.name)
        total_bytes = 0
        while True:
            chunk = await upload.read(CHUNK_SIZE)
            if not chunk:
                break
            total_bytes += len(chunk)
            if total_bytes > MAX_UPLOAD_SIZE:
                tmp_path.unlink(missing_ok=True)
                raise HTTPException(
                    status_code=413,
                    detail=f"Upload exceeds the {MAX_UPLOAD_SIZE_MB} MB limit.",
                )
            tmp.write(chunk)

    if total_bytes == 0:
        tmp_path.unlink(missing_ok=True)
        raise HTTPException(status_code=400, detail="The uploaded file is empty.")

    try:
        # Validate content; trust Pillow-detected format over the filename
        # extension for the downstream pipeline.
        effective_suffix = validate_uploaded_file(tmp_path, suffix)
        if effective_suffix != suffix:
            tmp_path = _move_to_suffix(tmp_path, effective_suffix, TEMP_DIR)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    return tmp_path, filename


@app.post("/compare")
@app.post("/api/v1/compare")
# TRACE: Compare two images — entry, exit, duration, and errors are logged.
@log_call(LOG)
async def compare_two_images(
    file_a: UploadFile = File(...),
    file_b: UploadFile = File(...),
):
    """Compare two images. Logs entry, exit, duration, and errors."""
    path_a: Path | None = None
    path_b: Path | None = None
    try:
        path_a, name_a = await _save_validated_image_upload(file_a)
        path_b, name_b = await _save_validated_image_upload(file_b)
        return await run_in_threadpool(
            compare_images,
            str(path_a),
            str(path_b),
            name_a=name_a,
            name_b=name_b,
        )
    except HTTPException:
        raise
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        raise HTTPException(
            status_code=413,
            detail=f"Image exceeds the maximum pixel limit ({MAX_IMAGE_PIXELS} pixels).",
        )
    except Exception:
        logger.error("Unexpected error during image comparison")
        raise HTTPException(
            status_code=500,
            detail="An internal error occurred during image comparison.",
        )
    finally:
        for p in (path_a, path_b):
            if p is not None:
                try:
                    p.unlink(missing_ok=True)
                except OSError:
                    logger.error("Failed to remove temporary compare upload")
        await file_a.close()
        await file_b.close()


@app.get("/examinations")
@app.get("/api/v1/examinations")
# TRACE: API list examinations — entry, exit, duration, and errors are logged.
@log_call(LOG)
async def api_list_examinations(limit: int = 50, q: str | None = None):
    """API list examinations. Logs entry, exit, duration, and errors."""
    items = await run_in_threadpool(list_examinations, limit=limit, query=q)
    return {"items": items, "count": len(items)}


@app.get("/examinations/{examination_id}")
@app.get("/api/v1/examinations/{examination_id}")
# TRACE: API get examination — entry, exit, duration, and errors are logged.
@log_call(LOG)
async def api_get_examination(examination_id: str):
    """API get examination. Logs entry, exit, duration, and errors."""
    item = await run_in_threadpool(get_examination, examination_id)
    if item is None:
        raise HTTPException(status_code=404, detail="Examination record not found.")
    return item


@app.patch("/examinations/{examination_id}/notes")
@app.patch("/api/v1/examinations/{examination_id}/notes")
# TRACE: API update notes — entry, exit, duration, and errors are logged.
@log_call(LOG)
async def api_update_notes(examination_id: str, payload: dict):
    """API update notes. Logs entry, exit, duration, and errors."""
    if not isinstance(payload, dict):
        raise HTTPException(status_code=400, detail="Payload must be a JSON object.")
    notes = payload.get("examiner_notes", "")
    if notes is None:
        notes = ""
    updated = await run_in_threadpool(update_examiner_notes, examination_id, str(notes))
    if not updated:
        raise HTTPException(status_code=404, detail="Examination record not found.")
    return {"examination_id": examination_id, "saved": True}


@app.delete("/examinations/{examination_id}")
@app.delete("/api/v1/examinations/{examination_id}")
# TRACE: API delete examination — entry, exit, duration, and errors are logged.
@log_call(LOG)
async def api_delete_examination(examination_id: str):
    """API delete examination. Logs entry, exit, duration, and errors."""
    deleted = await run_in_threadpool(delete_examination, examination_id)
    if not deleted:
        raise HTTPException(status_code=404, detail="Examination record not found.")
    return {"examination_id": examination_id, "deleted": True}


app.mount(
    "/",
    StaticFiles(directory=BASE_DIR / "static", html=True),
    name="static",
)
