"""One-command local workstation launcher for L-FDIE."""

from __future__ import annotations
# MODULE LOG: src/launcher.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import importlib.util
import socket
import sys
import threading
import time
import urllib.request
import webbrowser

from src.config import APP_VERSION, HOST, PORT
from src.logging_config import configure_logging


REQUIRED_MODULES = (
    "fastapi",
    "uvicorn",
    "numpy",
    "PIL",
    "cv2",
    "fitz",
    "dotenv",
    "multipart",
)


# TRACE: Check dependencies — entry, exit, duration, and errors are logged.
@log_call(LOG)
def check_dependencies() -> list[str]:
    """Check dependencies. Logs entry, exit, duration, and errors."""
    missing = []
    for mod in REQUIRED_MODULES:
        if importlib.util.find_spec(mod) is None:
            missing.append(mod)
    return missing


# TRACE: Internal helper: find open port — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _find_open_port(host: str, preferred_port: int) -> int:
    """Internal helper: find open port. Logs entry, exit, duration, and errors."""
    for candidate in range(preferred_port, preferred_port + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            if sock.connect_ex((host, candidate)) != 0:
                return candidate
    logger.warning("no open port in range; using preferred port %d", preferred_port)
    return preferred_port


# TRACE: Internal helper: open browser when ready — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _open_browser_when_ready(url: str) -> None:
    """Internal helper: open browser when ready. Logs entry, exit, duration, and errors."""
    for _ in range(40):
        try:
            with urllib.request.urlopen(url + "/health", timeout=1.0) as resp:
                if resp.status == 200:
                    webbrowser.open(url)
                    return
        except Exception:
            time.sleep(0.25)
    logger.warning("server did not become ready; open %s manually", url)


# TRACE: Main — entry, exit, duration, and errors are logged.
@log_call(LOG)
def main() -> int:
    # Entrypoint: configure stdlib logging (LFDIE_LOG_LEVEL, default INFO).
    """Main. Logs entry, exit, duration, and errors."""
    configure_logging()
    logger.info("L-FDIE launcher starting (version=%s)", APP_VERSION)

    missing = check_dependencies()
    if missing:
        logger.error("Missing required Python packages: %s", ", ".join(missing))
        print(
            "Missing required Python packages: " + ", ".join(missing),
            file=sys.stderr,
        )
        print("Install with: pip install -r requirements.txt", file=sys.stderr)
        return 1

    import uvicorn

    chosen_port = _find_open_port(HOST, PORT)
    url = f"http://{HOST}:{chosen_port}"
    logger.info("Starting L-FDIE v%s workstation at %s", APP_VERSION, url)
    print(f"Starting L-FDIE v{APP_VERSION} workstation at {url}")
    print("Press Ctrl+C to stop.")

    threading.Thread(target=_open_browser_when_ready, args=(url,), daemon=True).start()
    uvicorn.run("src.app:app", host=HOST, port=chosen_port, reload=False)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
