import os
from pathlib import Path

from dotenv import load_dotenv

# Load variables from a local .env file (if present) so that
# environment configuration is centralized in one place.
load_dotenv()


BASE_DIR = Path(__file__).resolve().parent.parent


# Processing Configuration
TILE_SIZE = int(os.getenv("TILE_SIZE", 256))

MAX_ENTROPY_THRESHOLD = float(
    os.getenv("MAX_ENTROPY_THRESHOLD", 7.2)
)

ELA_QUALITY = int(
    os.getenv("DEFAULT_ELA_QUALITY", 90)
)

VIDEO_SAMPLE_FPS = int(
    os.getenv("VIDEO_SAMPLE_FPS", 2)
)

ANOMALY_SCORE_THRESHOLD = float(
    os.getenv("ANOMALY_SCORE_THRESHOLD", 15.0)
)


# Application & reproducibility
APP_VERSION = "1.1.0"


# Safety / hardening limits
MAX_UPLOAD_SIZE_MB = int(os.getenv("MAX_UPLOAD_SIZE_MB", 25))

MAX_UPLOAD_SIZE = MAX_UPLOAD_SIZE_MB * 1024 * 1024

MAX_IMAGE_PIXELS = int(os.getenv("MAX_IMAGE_PIXELS", 40_000_000))

MAX_PDF_PAGES = int(os.getenv("MAX_PDF_PAGES", 100))


# Server Configuration
HOST = os.getenv("HOST", "127.0.0.1")

PORT = int(
    os.getenv("PORT", 8000)
)
