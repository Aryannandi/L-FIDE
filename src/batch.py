"""Lightweight CLI batch examination runner for L-FDIE.

Scans supported image and PDF files in an input directory, runs
``src.engine.analyze_file`` on each file with per-file error isolation, and
writes ``summary.csv`` and a lightweight ``manifest.json`` (with large base64
visualization data URIs stripped) into the output directory.

Original input files are never modified. All findings remain descriptive
measurements and experimental indicators with scope ``NOT_DETERMINED``.
"""

from __future__ import annotations
# MODULE LOG: src/batch.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import argparse
import csv
import json
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Sequence

from PIL import Image

from src.config import APP_VERSION, ELA_QUALITY, MAX_IMAGE_PIXELS
from src.logging_config import configure_logging
from src.engine import (
    SUPPORTED_DOCUMENT_FORMATS,
    SUPPORTED_IMAGE_FORMATS,
    analyze_file,
)
from src.processors.metadata import compute_sha256

Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS

SUPPORTED_EXTENSIONS: frozenset[str] = frozenset(
    f".{ext}" for ext in (SUPPORTED_IMAGE_FORMATS | SUPPORTED_DOCUMENT_FORMATS)
)

SUMMARY_COLUMNS: tuple[str, ...] = (
    "filename",
    "format",
    "sha256",
    "size_bytes",
    "assessment",
    "ela_mean",
    "noise_outliers",
    "copymove_clusters",
    "status",
)


# TRACE: Strip visualizations — entry, exit, duration, and errors are logged.
@log_call(LOG)
def strip_visualizations(value: Any) -> Any:
    """Recursively remove base64 image data URIs from an analysis payload."""

    if isinstance(value, dict):
        cleaned: dict[str, Any] = {}
        for key, item in value.items():
            if isinstance(item, str) and (
                key.endswith("_base64") or item.startswith("data:image/")
            ):
                continue
            cleaned[key] = strip_visualizations(item)
        return cleaned

    if isinstance(value, list):
        return [strip_visualizations(item) for item in value]

    return value


# TRACE: Discover files — entry, exit, duration, and errors are logged.
@log_call(LOG)
def discover_files(
    input_dir: Path,
    *,
    recursive: bool = False,
    limit: int | None = 50,
) -> list[Path]:
    """Return sorted supported image/PDF files inside ``input_dir``."""

    candidates = input_dir.rglob("*") if recursive else input_dir.iterdir()
    matched = [
        path
        for path in candidates
        if path.is_file() and path.suffix.lower() in SUPPORTED_EXTENSIONS
    ]
    matched.sort(key=lambda p: str(p.relative_to(input_dir)).lower())

    if limit is not None and limit > 0:
        return matched[:limit]
    return matched


# TRACE: Internal helper: safe dict — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _safe_dict(obj: Any) -> dict[str, Any]:
    """Internal helper: safe dict. Logs entry, exit, duration, and errors."""
    return obj if isinstance(obj, dict) else {}


# TRACE: Internal helper: extract summary row — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _extract_summary_row(
    file_path: Path,
    input_dir: Path,
    result: dict[str, Any],
) -> dict[str, Any]:
    """Map an ``analyze_file`` result into a flat ``summary.csv`` row."""

    record = _safe_dict(result.get("examination_record"))
    analysis = _safe_dict(result.get("analysis"))
    evidence = _safe_dict(analysis.get("evidence"))
    ela = _safe_dict(analysis.get("ela"))
    noise = _safe_dict(analysis.get("noise_residual"))
    copymove = _safe_dict(analysis.get("copy_move"))

    rel_name = str(file_path.relative_to(input_dir)).replace("\\", "/")
    return {
        "filename": rel_name or record.get("original_filename") or file_path.name,
        "format": result.get("format") or record.get("detected_format") or "",
        "sha256": record.get("sha256") or "",
        "size_bytes": record.get("size_bytes")
        if record.get("size_bytes") is not None
        else file_path.stat().st_size,
        "assessment": evidence.get("assessment") or "NOT_DETERMINED",
        "ela_mean": ela.get("mean_residual") if ela.get("mean_residual") is not None else "",
        "noise_outliers": (
            noise.get("outlier_tile_count")
            if noise.get("outlier_tile_count") is not None
            else ""
        ),
        "copymove_clusters": (
            copymove.get("cluster_count")
            if copymove.get("cluster_count") is not None
            else ""
        ),
        "status": result.get("status") or "analysis_complete",
    }


# TRACE: Internal helper: extract error row — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _extract_error_row(
    file_path: Path,
    input_dir: Path,
) -> dict[str, Any]:
    """Build a safe fallback CSV row when per-file analysis fails."""

    rel_name = str(file_path.relative_to(input_dir)).replace("\\", "/")
    try:
        size_bytes: int | str = file_path.stat().st_size
    except OSError:
        size_bytes = ""
    try:
        sha256 = compute_sha256(str(file_path))
    except OSError:
        sha256 = ""

    return {
        "filename": rel_name or file_path.name,
        "format": file_path.suffix.lstrip(".").upper() or "unknown",
        "sha256": sha256,
        "size_bytes": size_bytes,
        "assessment": "NOT_DETERMINED",
        "ela_mean": "",
        "noise_outliers": "",
        "copymove_clusters": "",
        "status": "error",
    }


# TRACE: Run batch — entry, exit, duration, and errors are logged.
@log_call(LOG)
def run_batch(
    input_dir: str | Path,
    output_dir: str | Path,
    *,
    ela_quality: int = ELA_QUALITY,
    limit: int = 50,
    recursive: bool = False,
) -> dict[str, Any]:
    """Run L-FDIE batch examination and write ``summary.csv`` and ``manifest.json``."""

    in_path = Path(input_dir).resolve()
    if not in_path.exists() or not in_path.is_dir():
        raise NotADirectoryError(f"Input directory does not exist: {input_dir}")

    if not 1 <= int(ela_quality) <= 100:
        raise ValueError("ela_quality must be between 1 and 100.")
    if int(limit) < 1:
        raise ValueError("limit must be at least 1.")

    out_path = Path(output_dir).resolve()
    out_path.mkdir(parents=True, exist_ok=True)

    all_matching = discover_files(in_path, recursive=recursive, limit=None)
    files = all_matching[: int(limit)]
    logger.info(
        "batch start; discovered=%d processing=%d recursive=%s",
        len(all_matching), len(files), recursive,
    )
    if not files:
        logger.warning("no supported image/PDF files to process; input_dir=%s", in_path)

    rows: list[dict[str, Any]] = []
    items: list[dict[str, Any]] = []
    succeeded_count = 0
    error_count = 0

    for file_path in files:
        rel_name = str(file_path.relative_to(in_path)).replace("\\", "/")
        try:
            raw_result = analyze_file(
                str(file_path),
                ela_quality=int(ela_quality),
                original_filename=file_path.name,
            )
            row = _extract_summary_row(file_path, in_path, raw_result)
            rows.append(row)
            items.append(
                {
                    "filename": file_path.name,
                    "relative_path": rel_name,
                    "status": row["status"],
                    "summary": row,
                    "result": strip_visualizations(raw_result),
                }
            )
            succeeded_count += 1
        except Exception as exc:  # noqa: BLE001
            # Per-file error isolation: log + continue; originals untouched.
            logger.error("batch item failed; file=%s error=%s", file_path.name, exc)
            row = _extract_error_row(file_path, in_path)
            rows.append(row)
            items.append(
                {
                    "filename": file_path.name,
                    "relative_path": rel_name,
                    "status": "error",
                    "summary": row,
                    "error": f"{type(exc).__name__}: {exc}",
                }
            )
            error_count += 1

    csv_path = out_path / "summary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(SUMMARY_COLUMNS))
        writer.writeheader()
        writer.writerows(rows)

    manifest: dict[str, Any] = {
        "software_version": APP_VERSION,
        "generated_utc": datetime.now(timezone.utc).isoformat(),
        "input_dir": str(in_path),
        "output_dir": str(out_path),
        "ela_quality": int(ela_quality),
        "limit": int(limit),
        "recursive": bool(recursive),
        "total_discovered": len(all_matching),
        "processed_count": len(files),
        "succeeded_count": succeeded_count,
        "error_count": error_count,
        "assessment_scope": (
            "NOT_DETERMINED (descriptive measurements and experimental indicators only)"
        ),
        "items": items,
    }

    manifest_path = out_path / "manifest.json"
    with manifest_path.open("w", encoding="utf-8") as handle:
        json.dump(manifest, handle, indent=2, ensure_ascii=False)

    return {
        "csv_path": str(csv_path),
        "manifest_path": str(manifest_path),
        "total_discovered": len(all_matching),
        "processed_count": len(files),
        "succeeded_count": succeeded_count,
        "error_count": error_count,
    }


# TRACE: Internal helper: build parser — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _build_parser() -> argparse.ArgumentParser:
    """Internal helper: build parser. Logs entry, exit, duration, and errors."""
    parser = argparse.ArgumentParser(
        prog="python -m src.batch",
        description=(
            "Run L-FDIE batch examination over supported images and PDFs, "
            "producing summary.csv and a lightweight manifest.json."
        ),
    )
    parser.add_argument(
        "input_dir",
        help="Directory containing image or PDF files to examine.",
    )
    parser.add_argument(
        "--output",
        "-o",
        required=True,
        dest="output_dir",
        help="Directory where summary.csv and manifest.json will be written.",
    )
    parser.add_argument(
        "--ela-quality",
        type=int,
        default=ELA_QUALITY,
        help=f"JPEG recompression quality for ELA (1-100, default: {ELA_QUALITY}).",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=50,
        help="Maximum number of files to process (default: 50).",
    )
    parser.add_argument(
        "--recursive",
        action="store_true",
        help="Recursively scan subdirectories inside input_dir.",
    )
    return parser


# TRACE: Main — entry, exit, duration, and errors are logged.
@log_call(LOG)
def main(argv: Sequence[str] | None = None) -> int:
    # Entrypoint: configure stdlib logging (LFDIE_LOG_LEVEL, default INFO).
    """Main. Logs entry, exit, duration, and errors."""
    configure_logging()

    parser = _build_parser()
    args = parser.parse_args(argv)

    if not 1 <= args.ela_quality <= 100:
        parser.error("--ela-quality must be between 1 and 100.")
    if args.limit < 1:
        parser.error("--limit must be at least 1.")

    try:
        summary = run_batch(
            args.input_dir,
            args.output_dir,
            ela_quality=args.ela_quality,
            limit=args.limit,
            recursive=args.recursive,
        )
    except NotADirectoryError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    print(
        f"Processed {summary['processed_count']} file(s) "
        f"({summary['succeeded_count']} succeeded, {summary['error_count']} error(s))."
    )
    print(f"CSV summary: {summary['csv_path']}")
    print(f"Manifest:    {summary['manifest_path']}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
