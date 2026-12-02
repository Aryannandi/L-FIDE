"""Step 1 dataset-prep tests: manifest schema, deterministic split, no leakage."""

from __future__ import annotations

import csv
import sys
import tempfile
import unittest
from collections import defaultdict
from pathlib import Path

from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "eval"))

import prepare_dataset as prep  # noqa: E402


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
SPLITS = {"train", "val", "test"}
LABELS = {"authentic", "tampered"}


def _png(path: Path, color=(120, 30, 200)) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    Image.new("RGB", (8, 8), color).save(path, format="PNG")
    return path


def _make_dataset(root: Path, n_sources: int = 10) -> None:
    """Create authentic + tampered variants per source + optional masks."""
    auth = root / "authentic"
    tamp = root / "tampered"
    masks = root / "masks"
    for i in range(1, n_sources + 1):
        stem = f"src{i:03d}"
        _png(auth / f"{stem}.png", color=(i * 7 % 255, 30, 200))
        _png(tamp / f"{stem}.png", color=(i * 7 % 255, 60, 100))
        # optional ground-truth mask for the tampered variant
        _png(masks / f"{stem}.png", color=(255, 255, 255))
    # a distractor that must NOT be treated as a sample
    (root / "tampered" / "notes.txt").write_text("not an image", encoding="utf-8")


def _read_manifest(root: Path) -> list[dict[str, str]]:
    with (root / prep.MANIFEST_NAME).open(newline="", encoding="utf-8") as handle:
        return list(csv.DictReader(handle))


class TestManifestSchema(unittest.TestCase):

    def test_manifest_schema(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_dataset(root, n_sources=10)

            rows = prep.prepare_dataset(root, seed=42)

            manifest_path = root / prep.MANIFEST_NAME
            self.assertTrue(manifest_path.is_file())

            # exact column schema + order
            with manifest_path.open(newline="", encoding="utf-8") as handle:
                reader = csv.reader(handle)
                header = next(reader)
            self.assertEqual(header, COLUMNS)
            self.assertEqual(list(rows[0].keys()), COLUMNS)
            self.assertEqual(prep.COLUMNS, COLUMNS)

            # one row per real image; distractor excluded
            self.assertEqual(len(rows), 20)  # 10 authentic + 10 tampered

            for row in rows:
                self.assertTrue(row["sample_id"])
                self.assertTrue(row["source_id"])
                self.assertIn(row["label"], LABELS)
                self.assertIn(row["split"], SPLITS)
                self.assertTrue(row["manipulation_type"])
                self.assertTrue(row["compression_history"])
                # file_path resolves to a real file under the root
                file_path = (root / row["file_path"]).resolve()
                self.assertTrue(file_path.is_file(), row["file_path"])
                self.assertIn(root.resolve(), file_path.parents)
                # mask_path empty or resolves to a real file
                if row["mask_path"]:
                    mask_path = (root / row["mask_path"]).resolve()
                    self.assertTrue(mask_path.is_file(), row["mask_path"])
                    self.assertIn("masks", mask_path.parts)

            # authentic + tampered sharing a stem share one source_id
            by_source = defaultdict(set)
            for row in rows:
                by_source[row["source_id"]].add(row["label"])
            self.assertEqual(len(by_source), 10)
            self.assertTrue(any(v == LABELS for v in by_source.values()))

            # tampered samples carry masks; authentic do not
            tamp = [r for r in rows if r["label"] == "tampered"]
            auth = [r for r in rows if r["label"] == "authentic"]
            self.assertTrue(all(r["mask_path"].endswith(".png") for r in tamp))
            self.assertTrue(all(r["mask_path"] == "" for r in auth))

    def test_csv_round_trip_matches_returned_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_dataset(root, n_sources=5)
            rows = prep.prepare_dataset(root, seed=7)
            on_disk = _read_manifest(root)
            self.assertEqual(rows, on_disk)

    def test_source_id_normalized_and_unique(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _png(root / "authentic" / "Foo.PNG")
            _png(root / "tampered" / "foo.png")
            rows = prep.prepare_dataset(root, seed=42)
            self.assertEqual({r["source_id"] for r in rows}, {"foo"})
            self.assertEqual(len({r["sample_id"] for r in rows}), len(rows))
            self.assertEqual(len({r["split"] for r in rows}), 1)  # one source -> one split


class TestDeterministicSplit(unittest.TestCase):

    def test_deterministic_same_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_dataset(root, n_sources=12)

            rows1 = prep.prepare_dataset(root, seed=123)
            csv1 = (root / prep.MANIFEST_NAME).read_bytes()
            rows2 = prep.prepare_dataset(root, seed=123)
            csv2 = (root / prep.MANIFEST_NAME).read_bytes()

            self.assertEqual(rows1, rows2)
            self.assertEqual(csv1, csv2)

    def test_reproducible_across_identical_datasets(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Path(tmp) / "a"
            b = Path(tmp) / "b"
            _make_dataset(a, n_sources=12)
            _make_dataset(b, n_sources=12)
            rows_a = prep.prepare_dataset(a, seed=99, output=Path(tmp) / "a.csv")
            rows_b = prep.prepare_dataset(b, seed=99, output=Path(tmp) / "b.csv")
            self.assertEqual(rows_a, rows_b)

    def test_assign_source_splits_deterministic(self):
        ids = [f"s{i}" for i in range(10)]
        m1 = prep.assign_source_splits(ids, seed=42)
        m2 = prep.assign_source_splits(list(reversed(ids)), seed=42)
        self.assertEqual(m1, m2)  # order-independent
        self.assertEqual(prep.assign_source_splits(ids, seed=42), m1)

    def test_strict_60_20_20_source_counts(self):
        # n=10 sources -> train 6 / val 2 / test 2
        ids = [f"s{i}" for i in range(10)]
        mapping = prep.assign_source_splits(ids, seed=42)
        counts = {s: list(mapping.values()).count(s) for s in SPLITS}
        self.assertEqual(counts, {"train": 6, "val": 2, "test": 2})

        # n=5 sources -> train 3 / val 1 / test 1
        mapping5 = prep.assign_source_splits([f"s{i}" for i in range(5)], seed=42)
        counts5 = {s: list(mapping5.values()).count(s) for s in SPLITS}
        self.assertEqual(counts5, {"train": 3, "val": 1, "test": 1})

    def test_fraction_validation(self):
        with self.assertRaises(ValueError):
            prep.assign_source_splits(["a"], train_fraction=0.5, val_fraction=0.2, test_fraction=0.2)

    def test_different_seed_changes_assignment(self):
        ids = [f"s{i}" for i in range(50)]
        m1 = prep.assign_source_splits(ids, seed=1)
        m2 = prep.assign_source_splits(ids, seed=2)
        self.assertNotEqual(m1, m2)


class TestZeroSourceIdLeakage(unittest.TestCase):

    def test_no_source_id_in_more_than_one_split(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_dataset(root, n_sources=25)
            rows = prep.prepare_dataset(root, seed=2024)

            split_of = {}
            for row in rows:
                src = row["source_id"]
                self.assertTrue(src)
                if src in split_of:
                    self.assertEqual(
                        split_of[src], row["split"],
                        f"source_id {src!r} leaked across splits",
                    )
                split_of[src] = row["split"]

            # disjoint source sets across splits; full coverage; no overlap
            sets = {
                s: {r["source_id"] for r in rows if r["split"] == s}
                for s in SPLITS
            }
            all_sources = set(split_of)
            self.assertEqual(set().union(*sets.values()), all_sources)
            self.assertEqual(sum(len(v) for v in sets.values()), len(all_sources))
            for a in SPLITS:
                for b in SPLITS:
                    if a < b:
                        self.assertFalse(sets[a] & sets[b])

            # every variant of a source (authentic + tampered) stays together
            labels_by_source = defaultdict(set)
            for row in rows:
                labels_by_source[row["source_id"]].add(row["split"])
            self.assertTrue(all(len(v) == 1 for v in labels_by_source.values()))

    def test_authentic_and_tampered_variants_not_split_apart(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            stem = "shared_source"
            _png(root / "authentic" / f"{stem}.png")
            _png(root / "tampered" / f"{stem}.png")
            _png(root / "masks" / f"{stem}.png", color=(255, 255, 255))
            # pad with other sources so splits are non-trivial
            _make_dataset(root, n_sources=10)

            rows = prep.prepare_dataset(root, seed=5)
            shared = [r for r in rows if r["source_id"] == stem]
            self.assertEqual(len(shared), 2)
            self.assertEqual(shared[0]["split"], shared[1]["split"])
            # mask is not a separate sample; tampered variant carries it
            tampered = next(r for r in shared if r["label"] == "tampered")
            self.assertTrue(tampered["mask_path"].endswith(f"masks/{stem}.png"))

    def test_check_no_leakage_raises(self):
        rows = [
            {"source_id": "x", "split": "train"},
            {"source_id": "x", "split": "test"},
        ]
        with self.assertRaises(RuntimeError):
            prep._check_no_leakage(rows)

    def test_every_split_filled_for_sufficient_sources(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_dataset(root, n_sources=10)
            rows = prep.prepare_dataset(root, seed=42)
            present = {r["split"] for r in rows}
            self.assertEqual(present, SPLITS)


class TestFormatsAndCustomDirs(unittest.TestCase):

    def test_tif_scanned(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = Image.new("RGB", (8, 8), (1, 2, 3))
            (root / "authentic").mkdir(parents=True)
            img.save(root / "authentic" / "scan.tif", format="TIFF")
            (root / "tampered").mkdir(parents=True)
            img.save(root / "tampered" / "scan.tif", format="TIFF")
            rows = prep.prepare_dataset(root, seed=42)
            self.assertEqual(len(rows), 2)
            self.assertTrue(all(r["file_path"].endswith(".tif") for r in rows))
            self.assertEqual({r["source_id"] for r in rows}, {"scan"})

    def test_custom_input_dirs(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            auth = base / "custom_auth"
            tamp = base / "custom_tamp"
            masks = base / "custom_masks"
            _png(auth / "a.png")
            _png(tamp / "b.png")
            _png(masks / "b.png", color=(255, 255, 255))
            out = base / "out" / "manifest.csv"

            rows = prep.prepare_dataset(
                base,
                authentic_dir=auth,
                tampered_dir=tamp,
                masks_dir=masks,
                output=out,
                seed=42,
            )
            self.assertTrue(out.is_file())
            self.assertEqual(len(rows), 2)
            tampered = next(r for r in rows if r["label"] == "tampered")
            self.assertTrue(tampered["mask_path"].endswith("custom_masks/b.png"))

    def test_masks_optional(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _png(root / "authentic" / "x.png")
            _png(root / "tampered" / "y.png")
            rows = prep.prepare_dataset(root, seed=42)
            self.assertTrue(all(r["mask_path"] == "" for r in rows))

    def test_compression_history_marker(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _png(root / "authentic" / "clean.png")
            _png(root / "authentic" / "clean_q75_recompressed.png")
            rows = prep.prepare_dataset(root, seed=42)
            hist = {r["sample_id"]: r["compression_history"] for r in rows}
            self.assertEqual(hist["authentic__clean.png"], "unknown")
            self.assertEqual(hist["authentic__clean_q75_recompressed.png"], "recompressed")

    def test_no_dataset_files_modified(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = _png(root / "authentic" / "x.png")
            before = img.read_bytes()
            prep.prepare_dataset(root, seed=42)
            self.assertEqual(img.read_bytes(), before)


class TestCli(unittest.TestCase):

    def test_main_creates_layout_and_manifest(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "benchmark"
            rc = prep.main([str(root), "--seed", "42"])
            self.assertEqual(rc, 0)
            self.assertTrue((root / prep.MANIFEST_NAME).is_file())
            # canonical empty structure created (non-destructive)
            self.assertTrue((root / "authentic").is_dir())
            self.assertTrue((root / "tampered").is_dir())
            self.assertTrue((root / "masks").is_dir())
            # header-only manifest for empty dataset
            rows = _read_manifest(root)
            self.assertEqual(rows, [])

    def test_main_with_populated_dataset(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _make_dataset(root, n_sources=10)
            rc = prep.main([str(root), "--seed", "42"])
            self.assertEqual(rc, 0)
            rows = _read_manifest(root)
            self.assertEqual(len(rows), 20)


if __name__ == "__main__":
    unittest.main()
