"""Step 1: reproducible dataset preparation for L-FDIE training & evaluation.

Organizes/indexes an ``authentic/`` + ``tampered/`` (+ optional ``masks/``)
dataset under ``data/benchmark/`` (or custom input dirs) and writes a
``dataset_manifest.csv`` describing every sample.

Output columns (exactly, in order):

    sample_id,source_id,label,manipulation_type,compression_history,split,file_path,mask_path

Splitting is **strict group-by-``source_id``**: every sample that shares a
``source_id`` (e.g. an authentic image and its tampered variant(s), or
multiple variants of the same source) is assigned to exactly one split.
Splits are ``train`` 60% / ``val`` 20% / ``test`` 20% over the *sources*
(not samples), shuffled deterministically with ``--seed`` (default 42).
No ``source_id`` ever appears in more than one split (zero data leakage);
this is re-checked before writing and raises ``RuntimeError`` if violated.

``file_path`` / ``mask_path`` are POSIX paths relative to the input root
(absolute fallback if a custom dir lies outside it); ``mask_path`` is empty
when no mask exists. ``source_id`` is the file stem, normalized so matching
authentic/tampered/masked variants share one source. ``compression_history``
is ``unknown`` unless the filename carries an explicit recompression marker
(e.g. ``q75``, ``recompressed``, ``resaved``, ``quality``), in which case it
is ``recompressed``. ``label`` is ``authentic``/``tampered``;
``manipulation_type`` is ``authentic`` for authentic samples, otherwise the
first-level subfolder under ``tampered/`` if present (e.g. ``tampered/
copy_move/...``) or ``tampered``.

Usage:

    python eval/prepare_dataset.py [INPUT_ROOT] [--seed 42]
        [--authentic-dir ...] [--tampered-dir ...] [--masks-dir ...]
        [--output data/benchmark/dataset_manifest.csv]
"""

from __future__ import annotations
# MODULE LOG: eval/prepare_dataset.py — traced functions log ENTER/EXIT/ERROR via log_call(LOG).
from src.observability import get_logger, log_call

LOG = get_logger(__name__)

import logging

logger = logging.getLogger(__name__)


import argparse
import csv
import random
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

# Supported image extensions (aligned with src.engine / src.app).
IMAGE_EXTENSIONS = {
    ".jpg", ".jpeg", ".png", ".bmp", ".tif", ".tiff", ".webp",
}

# Mask extensions searched under masks/ (masks are never samples).
MASK_EXTENSIONS = (
    ".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp",
)

# Recompression markers in filenames -> compression_history="recompressed".
RECOMPRESSION_MARKERS = (
    "recompress", "recompressed", "resaved", "resave", "re-save",
    "quality", "_q", "q75", "q90", "q95", "q50", "q60", "q70", "q80",
)

MANIFEST_NAME = "dataset_manifest.csv"

AUTHENTIC_DIRNAME = "authentic"
TAMPERED_DIRNAME = "tampered"
MASKS_DIRNAME = "masks"

LABEL_AUTHENTIC = "authentic"
LABEL_TAMPERED = "tampered"

SPLIT_TRAIN = "train"
SPLIT_VAL = "val"
SPLIT_TEST = "test"

COLUMNS = [
    "sample_id",
    "source_id",
    "label",
    "manipulation_type",
    "compression_history",
    "split",
    "file_path",
    "mask_path",
]

DEFAULT_INPUT_DIR = ROOT / "data" / "benchmark"
DEFAULT_SEED = 42
TRAIN_FRACTION = 0.6
VAL_FRACTION = 0.2
TEST_FRACTION = 0.2


# ---------------------------------------------------------------------------
# Discovery helpers
# ---------------------------------------------------------------------------

# TRACE: Internal helper: scan images — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _scan_images(directory: Path) -> list[Path]:
    """Sorted supported image files under ``directory`` (recursive)."""

    if not directory or not directory.is_dir():
        return []

    found: list[Path] = []
    for path in sorted(directory.rglob("*")):
        if not path.is_file():
            continue
        if path.suffix.lower() not in IMAGE_EXTENSIONS:
            continue
        rel = path.relative_to(directory)
        if any(part.startswith(".") for part in rel.parts):
            continue  # skip hidden files/dirs
        found.append(path)
    return found


# TRACE: Internal helper: source id — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _source_id(path: Path) -> str:
    """Group key for splitting: normalized file stem.

    Authentic + tampered + masked variants sharing a stem share a source.
    """

    return path.stem.strip().lower()


# TRACE: Internal helper: relpath — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _relpath(path: Path, root: Path) -> str:
    """Internal helper: relpath. Logs entry, exit, duration, and errors."""
    try:
        return path.resolve().relative_to(root.resolve()).as_posix()
    except ValueError:
        return path.resolve().as_posix()


# TRACE: Internal helper: compression history — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _compression_history(path: Path) -> str:
    """Internal helper: compression history. Logs entry, exit, duration, and errors."""
    name = path.stem.lower()
    for marker in RECOMPRESSION_MARKERS:
        if marker in name:
            return "recompressed"
    return "unknown"


# TRACE: Internal helper: find mask — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _find_mask(masks_dir: Path | None, source_stem: str) -> Path | None:
    """Internal helper: find mask. Logs entry, exit, duration, and errors."""
    if not masks_dir or not masks_dir.is_dir():
        return None
    for ext in MASK_EXTENSIONS:
        candidate = masks_dir / f"{source_stem}{ext}"
        if candidate.is_file():
            return candidate
    return None


# TRACE: Internal helper: manipulation type — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _manipulation_type(label: str, path: Path, label_root: Path) -> str:
    """Internal helper: manipulation type. Logs entry, exit, duration, and errors."""
    if label == LABEL_AUTHENTIC:
        return "authentic"
    rel = path.relative_to(label_root)
    if len(rel.parts) > 1:
        return rel.parts[0]  # nested tampered/<type>/...
    return LABEL_TAMPERED


# ---------------------------------------------------------------------------
# Strict group-by-source_id splitting
# ---------------------------------------------------------------------------

# TRACE: Assign source splits — entry, exit, duration, and errors are logged.
@log_call(LOG)
def assign_source_splits(
    source_ids,
    seed: int = DEFAULT_SEED,
    train_fraction: float = TRAIN_FRACTION,
    val_fraction: float = VAL_FRACTION,
    test_fraction: float = TEST_FRACTION,
) -> dict[str, str]:
    """Deterministically assign each unique ``source_id`` to one split.

    Sources are sorted, shuffled with ``random.Random(seed)``, then
    apportioned 60/20/20 (defaults) with boundary rounding:
    ``train`` gets ``round(n*train_fraction)``, ``test`` the remainder
    after ``round(n*(train_fraction+val_fraction))``. Guarantees no
    ``source_id`` appears in more than one split.
    """

    total = train_fraction + val_fraction + test_fraction
    if abs(total - 1.0) > 1e-9:
        raise ValueError(f"split fractions must sum to 1.0, got {total}")

    sources = sorted({str(s) for s in source_ids})
    rng = random.Random(seed)
    rng.shuffle(sources)

    n = len(sources)
    n_train = int(round(n * train_fraction))
    n_val_end = int(round(n * (train_fraction + val_fraction)))
    n_train = max(0, min(n_train, n))
    n_val_end = max(n_train, min(n_val_end, n))

    train = sources[:n_train]
    val = sources[n_train:n_val_end]
    test = sources[n_val_end:]

    mapping: dict[str, str] = {}
    for s in train:
        mapping[s] = SPLIT_TRAIN
    for s in val:
        mapping[s] = SPLIT_VAL
    for s in test:
        mapping[s] = SPLIT_TEST
    return mapping


# TRACE: Internal helper: check no leakage — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _check_no_leakage(rows: list[dict[str, str]]) -> None:
    """Raise RuntimeError if any source_id spans multiple splits."""

    seen: dict[str, str] = {}
    for row in rows:
        src = row["source_id"]
        split = row["split"]
        if src in seen and seen[src] != split:
            raise RuntimeError(
                f"data leakage: source_id {src!r} in both "
                f"{seen[src]!r} and {split!r}"
            )
        seen[src] = split


# ---------------------------------------------------------------------------
# Manifest construction
# ---------------------------------------------------------------------------

# TRACE: Prepare dataset — entry, exit, duration, and errors are logged.
@log_call(LOG)
def prepare_dataset(
    input_dir: Path | str = DEFAULT_INPUT_DIR,
    *,
    authentic_dir: Path | str | None = None,
    tampered_dir: Path | str | None = None,
    masks_dir: Path | str | None = None,
    output: Path | str | None = None,
    seed: int = DEFAULT_SEED,
    train_fraction: float = TRAIN_FRACTION,
    val_fraction: float = VAL_FRACTION,
    test_fraction: float = TEST_FRACTION,
) -> list[dict[str, str]]:
    """Scan a dataset, build rows, write ``dataset_manifest.csv``.

    Returns the list of manifest rows (also written to ``output``,
    default ``<input_root>/dataset_manifest.csv``). Does not move or
    modify any dataset files.
    """

    input_root = Path(input_dir).resolve()
    auth_root = Path(authentic_dir).resolve() if authentic_dir else input_root / AUTHENTIC_DIRNAME
    tamp_root = Path(tampered_dir).resolve() if tampered_dir else input_root / TAMPERED_DIRNAME
    masks_root = Path(masks_dir).resolve() if masks_dir else input_root / MASKS_DIRNAME

    out_path = Path(output).resolve() if output else input_root / MANIFEST_NAME

    samples: list[dict[str, str]] = []

    # Authentic samples (label=authentic).
    for image in _scan_images(auth_root):
        source_id = _source_id(image)
        rel = image.relative_to(auth_root).as_posix()
        samples.append({
            "sample_id": f"{LABEL_AUTHENTIC}__{rel}",
            "source_id": source_id,
            "label": LABEL_AUTHENTIC,
            "manipulation_type": "authentic",
            "compression_history": _compression_history(image),
            "file_path": _relpath(image, input_root),
            "mask_path": "",
        })

    # Tampered samples (label=tampered); attach optional ground-truth mask.
    for image in _scan_images(tamp_root):
        source_id = _source_id(image)
        rel = image.relative_to(tamp_root).as_posix()
        mask = _find_mask(masks_root, image.stem)
        samples.append({
            "sample_id": f"{LABEL_TAMPERED}__{rel}",
            "source_id": source_id,
            "label": LABEL_TAMPERED,
            "manipulation_type": _manipulation_type(LABEL_TAMPERED, image, tamp_root),
            "compression_history": _compression_history(image),
            "file_path": _relpath(image, input_root),
            "mask_path": _relpath(mask, input_root) if mask else "",
        })

    # Strict group-by-source_id split over sources (not samples).
    split_map = assign_source_splits(
        [s["source_id"] for s in samples],
        seed=seed,
        train_fraction=train_fraction,
        val_fraction=val_fraction,
        test_fraction=test_fraction,
    )

    rows: list[dict[str, str]] = []
    for s in samples:
        rows.append({
            "sample_id": s["sample_id"],
            "source_id": s["source_id"],
            "label": s["label"],
            "manipulation_type": s["manipulation_type"],
            "compression_history": s["compression_history"],
            "split": split_map[s["source_id"]],
            "file_path": s["file_path"],
            "mask_path": s["mask_path"],
        })

    rows.sort(key=lambda r: (r["sample_id"],))

    # Zero data leakage guarantee before writing anything.
    _check_no_leakage(rows)

    out_path.parent.mkdir(parents=True, exist_ok=True)
    with out_path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)

    return rows


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

# TRACE: Internal helper: build parser — entry, exit, duration, and errors are logged.
@log_call(LOG)
def _build_parser() -> argparse.ArgumentParser:
    """Internal helper: build parser. Logs entry, exit, duration, and errors."""
    parser = argparse.ArgumentParser(
        description="Prepare a reproducible dataset manifest (Step 1)."
    )
    parser.add_argument(
        "input_dir", type=Path, nargs="?", default=DEFAULT_INPUT_DIR,
        help="Dataset root containing authentic/ and tampered/ (+ optional masks/). "
             f"Default: {DEFAULT_INPUT_DIR}",
    )
    parser.add_argument("--authentic-dir", type=Path, default=None)
    parser.add_argument("--tampered-dir", type=Path, default=None)
    parser.add_argument("--masks-dir", type=Path, default=None)
    parser.add_argument(
        "--output", type=Path, default=None,
        help=f"Manifest CSV path. Default: <input_root>/{MANIFEST_NAME}",
    )
    parser.add_argument("--seed", type=int, default=DEFAULT_SEED)
    parser.add_argument("--train-fraction", type=float, default=TRAIN_FRACTION)
    parser.add_argument("--val-fraction", type=float, default=VAL_FRACTION)
    parser.add_argument("--test-fraction", type=float, default=TEST_FRACTION)
    return parser


# TRACE: Main — entry, exit, duration, and errors are logged.
@log_call(LOG)
def main(argv: list[str] | None = None) -> int:
    """Main. Logs entry, exit, duration, and errors."""
    args = _build_parser().parse_args(argv)

    # Create the canonical layout if missing (non-destructive).
    root = args.input_dir.resolve()
    root.mkdir(parents=True, exist_ok=True)
    if args.authentic_dir is None:
        (root / AUTHENTIC_DIRNAME).mkdir(parents=True, exist_ok=True)
    if args.tampered_dir is None:
        (root / TAMPERED_DIRNAME).mkdir(parents=True, exist_ok=True)
    if args.masks_dir is None:
        (root / MASKS_DIRNAME).mkdir(parents=True, exist_ok=True)

    rows = prepare_dataset(
        args.input_dir,
        authentic_dir=args.authentic_dir,
        tampered_dir=args.tampered_dir,
        masks_dir=args.masks_dir,
        output=args.output,
        seed=args.seed,
        train_fraction=args.train_fraction,
        val_fraction=args.val_fraction,
        test_fraction=args.test_fraction,
    )

    output_path = args.output.resolve() if args.output else (root / MANIFEST_NAME)
    counts = {SPLIT_TRAIN: 0, SPLIT_VAL: 0, SPLIT_TEST: 0}
    sources_by_split = {SPLIT_TRAIN: set(), SPLIT_VAL: set(), SPLIT_TEST: set()}
    for row in rows:
        counts[row["split"]] += 1
        sources_by_split[row["split"]].add(row["source_id"])

    print(f"Wrote {output_path}")
    print(f"samples: {len(rows)}  "
          f"train={counts[SPLIT_TRAIN]} val={counts[SPLIT_VAL]} test={counts[SPLIT_TEST]}")
    print(f"unique sources: {len({r['source_id'] for r in rows})}  "
          f"train={len(sources_by_split[SPLIT_TRAIN])} "
          f"val={len(sources_by_split[SPLIT_VAL])} "
          f"test={len(sources_by_split[SPLIT_TEST])}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
