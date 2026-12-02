"""Step 2 tests for eval/calibrate.py.

Covers STRICT `test`-split exclusion, output `calibrated_config.json`
schema, and calibration behavior (threshold selection under FPR<=0.10,
fusion weights, deterministic reproducibility).
"""

from __future__ import annotations

import csv
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT / "eval"))

import calibrate as cal  # noqa: E402


COLUMNS = [
    "sample_id", "source_id", "label", "manipulation_type",
    "compression_history", "split", "file_path", "mask_path",
]
FEATURES = ["ela_max_tile_z", "noise_outlier_count", "copymove_clusters", "dct_candidate_count"]

CONFIG_REQUIRED_KEYS = {
    "version", "method", "seed", "deterministic", "device", "features",
    "splits_used", "excluded_splits", "test_split_touched",
    "n_train", "n_val", "n_samples", "n_positive", "n_negative", "n_skipped_unreadable",
    "feature_thresholds", "normalization", "weights", "bias", "decision_threshold",
    "max_fpr", "fpr_target_low", "fpr_target_high", "target_fpr",
    "calibration_metrics", "label_mapping", "ela_quality",
}


def _write_jpeg(path: Path, *, tampered: bool, seed: int = 0) -> Path:
    rng = np.random.default_rng(seed)
    img = rng.integers(0, 255, (128, 128, 3), dtype=np.uint8)
    if tampered:
        img[64:96, 64:96] = img[16:48, 16:48]  # copy-move patch
    path.parent.mkdir(parents=True, exist_ok=True)
    cv2.imwrite(str(path), img, [cv2.IMWRITE_JPEG_QUALITY, 95])
    return path


def _make_manifest(root: Path, *, n_sources: int = 8, include_test: bool = True) -> Path:
    """Build synthetic dataset + dataset_manifest.csv; returns manifest path."""

    rows = []
    n_train_val = n_sources - (1 if include_test else 0)
    for i in range(1, n_sources + 1):
        stem = f"src{i:03d}"
        label = "tampered" if i % 2 == 0 else "authentic"
        # train/val split; reserve last source as `test`
        if include_test and i == n_sources:
            split = "test"
        else:
            split = "train" if i <= max(1, n_train_val * 3 // 5) else "val"

        if label == "tampered":
            img = _write_jpeg(root / "tampered" / f"{stem}.jpg", tampered=True, seed=i)
            rel = f"tampered/{stem}.jpg"
        else:
            img = _write_jpeg(root / "authentic" / f"{stem}.jpg", tampered=False, seed=i)
            rel = f"authentic/{stem}.jpg"

        rows.append({
            "sample_id": f"{label}__{stem}.jpg",
            "source_id": stem,
            "label": label,
            "manipulation_type": label,
            "compression_history": "unknown",
            "split": split,
            "file_path": rel,
            "mask_path": "",
        })

    manifest = root / "dataset_manifest.csv"
    with manifest.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    return manifest


class TestSplitExclusion(unittest.TestCase):

    def test_load_calibration_rows_only_train_val(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _make_manifest(root, n_sources=8, include_test=True)
            rows = cal.load_calibration_rows(manifest)
            splits = {r["split"].strip().lower() for r in rows}
            self.assertTrue(splits.issubset({"train", "val"}))
            self.assertNotIn("test", splits)
            self.assertEqual(len(rows) + 1, 8)  # test row dropped

    def test_unknown_splits_excluded(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _make_manifest(root, n_sources=6, include_test=False)
            # inject a `test` row AND a `holdout` row
            with manifest.open("a", newline="", encoding="utf-8") as handle:
                w = csv.DictWriter(handle, fieldnames=COLUMNS)
                w.writerow({"sample_id": "t", "source_id": "t", "label": "tampered",
                            "manipulation_type": "tampered", "compression_history": "unknown",
                            "split": "test", "file_path": "tampered/nope.jpg", "mask_path": ""})
                w.writerow({"sample_id": "h", "source_id": "h", "label": "authentic",
                            "manipulation_type": "authentic", "compression_history": "unknown",
                            "split": "holdout", "file_path": "authentic/nope.jpg", "mask_path": ""})
            rows = cal.load_calibration_rows(manifest)
            self.assertTrue(all(r["split"].lower() in {"train", "val"} for r in rows))
            self.assertEqual(len(rows), 6)

    def test_test_split_never_touches_test_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _make_manifest(root, n_sources=8, include_test=True)

            # Find the test row; point it at a poisoned path + create a sentinel.
            with manifest.open(newline="", encoding="utf-8") as handle:
                rows = list(csv.DictReader(handle))
            test_rows = [r for r in rows if r["split"] == "test"]
            self.assertEqual(len(test_rows), 1)
            test_row = test_rows[0]

            # sentinel test image that must NEVER be read/feature-extracted
            sentinel = root / test_row["file_path"]
            sentinel_bytes_before = sentinel.read_bytes()

            out = root / "calibrated_config.json"
            real_extract = cal.extract_features
            with mock.patch("calibrate.extract_features", wraps=real_extract) as spy:
                config = cal.calibrate(manifest, output=out, seed=42)

            # extract_features never called with the test sample path
            test_abs = str((root / test_row["file_path"]).resolve())
            called_paths = [str(c.args[0]) for c in spy.call_args_list]
            self.assertNotIn(test_abs, called_paths)
            self.assertFalse(any(test_row["file_path"].split("/")[-1] in p and "test" in p.lower()
                                 and test_row["source_id"] in p for p in called_paths))
            self.assertFalse(any(test_row["source_id"] in Path(p).name for p in called_paths))

            # counts exclude test
            self.assertEqual(config["n_samples"], 7)
            self.assertEqual(config["n_train"] + config["n_val"], 7)
            self.assertEqual(config["n_positive"] + config["n_negative"], 7)
            self.assertFalse(config["test_split_touched"])
            self.assertNotIn("test", config["splits_used"])
            self.assertIn("test", config["excluded_splits"])

            # sentinel file unmodified
            self.assertEqual(sentinel.read_bytes(), sentinel_bytes_before)

    def test_no_test_only_dataset_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            _write_jpeg(root / "authentic" / "a.jpg", tampered=False)
            manifest = root / "dataset_manifest.csv"
            with manifest.open("w", newline="", encoding="utf-8") as handle:
                w = csv.DictWriter(handle, fieldnames=COLUMNS)
                w.writeheader()
                w.writerow({"sample_id": "a", "source_id": "a", "label": "authentic",
                            "manipulation_type": "authentic", "compression_history": "unknown",
                            "split": "test", "file_path": "authentic/a.jpg", "mask_path": ""})
            with self.assertRaises(RuntimeError):
                cal.calibrate(manifest, output=root / "out.json")


class TestConfigSchema(unittest.TestCase):

    def test_calibrated_config_schema_and_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _make_manifest(root, n_sources=8, include_test=True)
            out = root / "eval" / "calibrated_config.json"

            config = cal.calibrate(manifest, output=out, seed=123, max_fpr=0.10)

            # written + valid JSON
            self.assertTrue(out.is_file())
            on_disk = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(on_disk, config)

            # required schema keys
            missing = CONFIG_REQUIRED_KEYS - set(config.keys())
            self.assertEqual(missing, set(), f"missing keys: {missing}")

            # features
            self.assertEqual(config["features"], FEATURES)
            self.assertEqual(list(config["feature_thresholds"].keys()), FEATURES)
            self.assertTrue(all(isinstance(v, (int, float)) for v in config["feature_thresholds"].values()))

            # normalization + weights shapes
            self.assertEqual(len(config["normalization"]["mean"]), len(FEATURES))
            self.assertEqual(len(config["normalization"]["scale"]), len(FEATURES))
            self.assertEqual(len(config["weights"]), len(FEATURES))
            self.assertTrue(all(isinstance(v, (int, float)) for v in config["weights"]))
            self.assertIsInstance(config["bias"], (int, float))
            self.assertIsInstance(config["decision_threshold"], (int, float))

            # FPR objective
            self.assertEqual(config["max_fpr"], 0.10)
            self.assertEqual(config["fpr_target_low"], 0.05)
            self.assertEqual(config["fpr_target_high"], 0.10)
            self.assertIn("fpr", config["calibration_metrics"])
            self.assertIn("f1", config["calibration_metrics"])
            self.assertLessEqual(config["calibration_metrics"]["fpr"], 0.10 + 1e-9)

            # provenance / discipline
            self.assertEqual(config["seed"], 123)
            self.assertTrue(config["deterministic"])
            self.assertEqual(config["device"], "cpu")
            self.assertEqual(config["splits_used"], ["train", "val"])
            self.assertEqual(config["label_mapping"], {"authentic": 0, "tampered": 1})
            self.assertIn(config["method"], {"logistic_fusion", "linear_fusion"})

    def test_linear_method(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _make_manifest(root, n_sources=8, include_test=True)
            config = cal.calibrate(manifest, output=root / "c.json", method="linear", seed=1)
            self.assertEqual(config["method"], "linear_fusion")
            self.assertEqual(len(config["weights"]), len(FEATURES))

    def test_default_output_path_name(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _make_manifest(root, n_sources=8, include_test=True)
            out = root / "calibrated_config.json"
            cal.calibrate(manifest, output=out)
            self.assertTrue(out.is_file())
            json.loads(out.read_text(encoding="utf-8"))


class TestCalibrationBehavior(unittest.TestCase):

    def test_threshold_perfect_separation(self):
        y = [0, 0, 0, 0, 1, 1, 1, 1]
        scores = [0.1, 0.2, 0.3, 0.4, 0.6, 0.7, 0.8, 0.9]
        t, m = cal.select_decision_threshold(y, scores, max_fpr=0.10)
        self.assertEqual(m["fpr"], 0.0)
        self.assertEqual(m["f1"], 1.0)
        self.assertEqual(m["precision"], 1.0)
        self.assertEqual(m["recall"], 1.0)
        self.assertGreater(t, 0.4)
        self.assertLessEqual(t, 0.6)

    def test_fpr_constraint_respected(self):
        rng = np.random.default_rng(0)
        y = (rng.random(200) < 0.4).astype(int).tolist()
        scores = (rng.random(200)).tolist()
        for max_fpr in (0.05, 0.10):
            _, m = cal.select_decision_threshold(y, scores, max_fpr=max_fpr)
            self.assertLessEqual(m["fpr"], max_fpr + 1e-9)

    def test_always_feasible_reject_all(self):
        # even with no separation, FPR<=max_fpr has a solution
        y = [0, 1, 0, 1, 0, 1]
        scores = [0.5] * 6
        t, m = cal.select_decision_threshold(y, scores, max_fpr=0.10)
        self.assertLessEqual(m["fpr"], 0.10 + 1e-9)

    def test_targets_fpr_band_and_max_f1(self):
        # maximize F1 subject to FPR<=0.10
        y = [0, 0, 0, 0, 0, 1, 1, 1, 1, 1]
        scores = [0.1, 0.15, 0.2, 0.25, 0.45, 0.55, 0.6, 0.65, 0.7, 0.9]
        t, m = cal.select_decision_threshold(y, scores, max_fpr=0.10, fpr_target_low=0.05, fpr_target_high=0.10)
        self.assertLessEqual(m["fpr"], 0.10 + 1e-9)
        self.assertGreaterEqual(m["f1"], 0.8)

    def test_per_feature_threshold_calibration(self):
        y = [0, 0, 0, 0, 1, 1, 1, 1]
        scores = [0, 0, 0, 0, 1, 1, 1, 1]
        t = cal._calibrate_feature_threshold(y, scores, max_fpr=0.10)
        # perfectly separated feature -> threshold between classes
        self.assertGreater(t, 0)
        self.assertLessEqual(t, 1)

    def test_logistic_fusion_weights_learnable(self):
        # separable data -> nonzero weights, positive class scored higher
        rng = np.random.default_rng(3)
        X = np.vstack([rng.normal(0, 0.1, (20, 4)), rng.normal(3, 0.1, (20, 4))])
        y = np.array([0] * 20 + [1] * 20)
        w, b = cal._fit_logistic_regression(X, y)
        self.assertEqual(w.shape, (4,))
        pos = (1.0 / (1.0 + np.exp(-(X @ w + b))))[y == 1].mean()
        neg = (1.0 / (1.0 + np.exp(-(X @ w + b))))[y == 0].mean()
        self.assertGreater(pos, neg)

    def test_linear_fusion_weights(self):
        rng = np.random.default_rng(4)
        X = np.vstack([rng.normal(0, 0.1, (20, 4)), rng.normal(3, 0.1, (20, 4))])
        y = np.array([0] * 20 + [1] * 20)
        w, b = cal._fit_linear_fusion(X, y)
        self.assertEqual(w.shape, (4,))
        self.assertGreater((X @ w + b)[y == 1].mean(), (X @ w + b)[y == 0].mean())

    def test_deterministic_reproducible(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _make_manifest(root, n_sources=8, include_test=True)
            c1 = cal.calibrate(manifest, output=root / "c1.json", seed=42)
            c2 = cal.calibrate(manifest, output=root / "c2.json", seed=42)
            # identical config fields
            for key in ("weights", "bias", "decision_threshold", "feature_thresholds",
                        "normalization", "calibration_metrics", "n_samples"):
                self.assertEqual(c1[key], c2[key], key)
            # byte-identical output (output path is not embedded in config)
            self.assertEqual((root / "c1.json").read_bytes(), (root / "c2.json").read_bytes())

    def test_feature_extraction_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            img = _write_jpeg(root / "x.jpg", tampered=True, seed=1)
            feats = cal.extract_features(img, ela_quality=90)
            self.assertIsNotNone(feats)
            self.assertEqual(set(feats.keys()), set(FEATURES))
            self.assertTrue(all(isinstance(v, float) for v in feats.values()))
            self.assertTrue(all(v >= 0.0 for v in feats.values()))

    def test_feature_extraction_unreadable_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            p = Path(tmp) / "nope.jpg"
            p.write_bytes(b"not an image")
            self.assertIsNone(cal.extract_features(p))


if __name__ == "__main__":
    unittest.main()
