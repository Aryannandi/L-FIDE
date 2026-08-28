import os
from pathlib import Path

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


# Server Configuration
HOST = os.getenv("HOST", "127.0.0.1")

PORT = int(
    os.getenv("PORT", 8000)
)