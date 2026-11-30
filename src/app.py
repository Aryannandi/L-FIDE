import logging
import tempfile
import warnings
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, UploadFile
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

        return {
            "filename": filename,
            "size_bytes": total_bytes,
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


@app.post("/export/pdf")
@app.post("/api/v1/export/pdf")
async def export_pdf(payload: dict = Body(...)):
    """
    Build a clean, readable multi-section forensic examination PDF.

    Accepts `{"examination": ..., "examiner_notes": "..."}` where
    `examination` is the result dict returned by analyze_file.
    Examiner notes are human-authored and clearly separated from
    machine outputs.
    """
    if not isinstance(payload, dict):
        raise HTTPException(
            status_code=400,
            detail="Payload must be a JSON object with 'examination' and 'examiner_notes'.",
        )

    examination = payload.get("examination")
    examiner_notes = payload.get("examiner_notes", "")

    if examination is None:
        raise HTTPException(
            status_code=400,
            detail="Missing required 'examination' field.",
        )

    if not isinstance(examination, dict):
        raise HTTPException(
            status_code=400,
            detail="'examination' must be a JSON object.",
        )

    if examiner_notes is None:
        examiner_notes = ""
    elif not isinstance(examiner_notes, str):
        examiner_notes = str(examiner_notes)

    examination_obj = examination
    if ("analysis" not in examination_obj) and isinstance(examination_obj.get("result"), dict):
        examination_obj = examination_obj["result"]

    try:
        pdf_bytes = await run_in_threadpool(
            build_examination_pdf,
            examination_obj,
            examiner_notes,
        )
    except Exception:
        logger.exception("Failed to build examination PDF report")
        raise HTTPException(
            status_code=500,
            detail="Failed to generate the PDF report.",
        )

    examination_record = examination_obj.get("examination_record", {})
    if not isinstance(examination_record, dict):
        examination_record = {}
    examination_id = examination_record.get("examination_id") or "report"
    safe_examination_id = "".join(
        ch for ch in str(examination_id) if ch.isalnum() or ch in ("-", "_")
    ) or "report"

    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'attachment; filename="lfdie-report-{safe_examination_id}.pdf"'
            )
        },
    )


app.mount(
    "/",
    StaticFiles(directory=BASE_DIR / "static", html=True),
    name="static",
)
