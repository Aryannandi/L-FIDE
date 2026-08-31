from pathlib import Path
from src.processors.spatial import analyze_spatial
import cv2

from src.processors.ela import analyze_ela
from src.processors.entropy import analyze_entropy
from src.processors.pdf import analyze_pdf

SUPPORTED_IMAGE_FORMATS = {
    "jpg",
    "jpeg",
    "png",
    "bmp",
    "tiff",
    "webp"
}

SUPPORTED_DOCUMENT_FORMATS = {
    "pdf"
}

SUPPORTED_VIDEO_FORMATS = {
    "mp4",
    "avi",
    "mov",
    "mkv"
}


def analyze_file(file_path: str) -> dict:
    """
    Detect file type and run the appropriate
    forensic analysis pipeline.
    """

    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(
            f"File not found: {file_path}"
        )

    extension = path.suffix.lower().replace(".", "")

    # -------------------------
    # JPEG PIPELINE
    # -------------------------

    if extension in {"jpg", "jpeg"}:

        image = cv2.imread(str(path))

        if image is None:
            raise ValueError(
                "Unable to read image"
            )

        entropy_result = analyze_entropy(image)

        ela_result = analyze_ela(str(path))

        return {
            "file_type": "image",
            "format": "JPEG",

            "analysis": {
                "entropy": entropy_result,
                "ela": {
                    "anomaly_score":
                        ela_result["anomaly_score"],

                    "mean_residual":
                        ela_result["mean_residual"],

                    "max_residual":
                        ela_result["max_residual"],

                    "nonzero_ratio":
                        ela_result["nonzero_ratio"]
                }
            },

            "status": "analysis_complete"
        }

    # -------------------------
    # non-JPEG IMAGE PIPELINE
    # -------------------------

    elif extension in {"png", "bmp", "tiff", "webp"}:

        image = cv2.imread(str(path))

        if image is None:
            raise ValueError(
                "Unable to read image"
            )

        entropy_result = analyze_entropy(image)

        spatial_result = analyze_spatial(image)

        return {
            "file_type": "image",
            "format": extension.upper(),

            "analysis": {
                "entropy": entropy_result,
                "spatial": spatial_result
            },

            "status": "analysis_complete"
        }

   # -------------------------
# PDF PIPELINE
# -------------------------

    elif extension == "pdf":

        pdf_result = analyze_pdf(str(path))

        return {
            "file_type": "document",
            "format": "PDF",
            "analysis": pdf_result,
            "status": "analysis_complete"
        }

    # -------------------------
    # VIDEO PIPELINE
    # -------------------------

    elif extension in SUPPORTED_VIDEO_FORMATS:

        return {
            "file_type": "video",
            "format": extension.upper(),
            "status": "pipeline_pending"
        }

    # -------------------------
    # UNSUPPORTED
    # -------------------------

    return {
        "file_type": "unknown",
        "format": extension or "unknown",
        "status": "unsupported"
    }