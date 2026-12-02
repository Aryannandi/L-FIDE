# MODULE LOG: src/config.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging
import os
from pathlib import Path

from dotenv import load_dotenv

from src.logging_config import configure_logging  # noqa: F401  re-export

logger = logging.getLogger(__name__)

# Load variables from a local .env file (if present) so that
# environment configuration is centralized in one place.
if not load_dotenv():
    logger.warning("no .env file found; using process environment only")


BASE_DIR = Path(__file__).resolve().parent.parent


# TRACE: Internal helper: int env — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _int_env(name: str, default: int) -> int:
    """Read an integer env var; log concise warning + error + re-raise if invalid."""

    raw = os.getenv(name)
    if raw is None:
        return int(default)
    try:
        return int(raw)
    except (TypeError, ValueError):
        logger.warning("invalid integer for %s=%r; expected an integer", name, raw)
        logger.error("configuration invalid; cannot continue with %s=%r", name, raw)
        raise


# TRACE: Internal helper: float env — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _float_env(name: str, default: float) -> float:
    """Read a float env var; log concise warning + error + re-raise if invalid."""

    raw = os.getenv(name)
    if raw is None:
        return float(default)
    try:
        return float(raw)
    except (TypeError, ValueError):
        logger.warning("invalid number for %s=%r; expected a float", name, raw)
        logger.error("configuration invalid; cannot continue with %s=%r", name, raw)
        raise


# Processing Configuration
TILE_SIZE = _int_env("TILE_SIZE", 256)

MAX_ENTROPY_THRESHOLD = _float_env("MAX_ENTROPY_THRESHOLD", 7.2)

ELA_QUALITY = _int_env("DEFAULT_ELA_QUALITY", 90)

VIDEO_SAMPLE_FPS = _int_env("VIDEO_SAMPLE_FPS", 2)

ANOMALY_SCORE_THRESHOLD = _float_env("ANOMALY_SCORE_THRESHOLD", 15.0)


# Application & reproducibility
APP_VERSION = "1.1.0"


# Safety / hardening limits
MAX_UPLOAD_SIZE_MB = _int_env("MAX_UPLOAD_SIZE_MB", 25)

MAX_UPLOAD_SIZE = MAX_UPLOAD_SIZE_MB * 1024 * 1024

MAX_IMAGE_PIXELS = _int_env("MAX_IMAGE_PIXELS", 40_000_000)

MAX_PDF_PAGES = _int_env("MAX_PDF_PAGES", 100)

# Persistent local storage
EXAMINATIONS_DIR = Path(
    os.getenv("LFDIE_EXAMINATIONS_DIR", str(BASE_DIR / "examinations"))
)
EXAMINATIONS_DB_PATH = EXAMINATIONS_DIR / "lfdie.db"


# Server Configuration
HOST = os.getenv("HOST", "127.0.0.1")

PORT = _int_env("PORT", 8000)


# ---------------------------------------------------------------------------
# Logging (configure_logging lives in src.logging_config)
# ---------------------------------------------------------------------------

logger.info(
    "Configuration loaded; app_version=%s tile_size=%s ela_quality=%s "
    "max_upload_size_mb=%s examinations_dir=%s host=%s port=%s",
    APP_VERSION, TILE_SIZE, ELA_QUALITY, MAX_UPLOAD_SIZE_MB,
    EXAMINATIONS_DIR, HOST, PORT,
)


