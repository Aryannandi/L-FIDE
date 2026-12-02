"""Tests for Step 3/4 held-out evaluation, ablation, robustness, and report."""

from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path

import numpy as np
from PIL import Image

from eval.calibrate import calibrate
from eval.evaluate_suite import _pr_auc, _roc_auc, load_test_rows, run_evaluation
from eval.prepare_dataset import prepare_dataset


class TestEvaluateSuite(unittest.TestCase):
    def test_auc_helpers(self) -> None:
        y_true = [0, 0, 1, 1]
        y_score = [0.1, 0.2, 0.8, 0.9]
        self.assertAlmostEqual(_roc_auc(y_true, y_score), 1.0, places=4)
        self.assertAlmostEqual(_pr_auc(y_true, y_score), 1.0, places=4)

    def test_end_to_end_calibration_and_evaluation(self) -> None:
        rng = np.random.default_rng(7)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            auth_dir = root / "authentic"
            tamp_dir = root / "tampered"
            mask_dir = root / "masks"
            auth_dir.mkdir()
            tamp_dir.mkdir()
            mask_dir.mkdir()

            for i in range(10):
                arr = rng.integers(40, 200, size=(96, 96, 3), dtype=np.uint8)
                Image.fromarray(arr).save(auth_dir / f"src_{i}.jpg", quality=92)
                t_arr = arr.copy()
                t_arr[24:64, 24:64] = 250
                Image.fromarray(t_arr).save(tamp_dir / f"src_{i}.jpg", quality=92)
                mask = np.zeros((96, 96), dtype=np.uint8)
                mask[24:64, 24:64] = 255
                Image.fromarray(mask).save(mask_dir / f"src_{i}.png")

            manifest = root / "dataset_manifest.csv"
            prepare_dataset(root, seed=42)
            test_rows = load_test_rows(manifest)
            self.assertGreater(len(test_rows), 0)

            cfg_path = root / "calibrated_config.json"
            calibrate(manifest, output=cfg_path, data_root=root)
            self.assertTrue(cfg_path.exists())

            json_out = root / "calibration_results.json"
            md_out = root / "calibration_report.md"
            res = run_evaluation(
                manifest_path=manifest,
                config_path=cfg_path,
                data_root=root,
                json_out=json_out,
                md_out=md_out,
            )
            self.assertTrue(json_out.exists())
            self.assertTrue(md_out.exists())
            self.assertIn("classification", res["test"])
            self.assertIn("ablation", res["test"])
            self.assertIn("robustness", res)
            self.assertIn("JPEG Q=75", res["robustness"])
            self.assertLess(res["test"]["resources"]["peak_ram_mb"], 500.0)


if __name__ == "__main__":
    unittest.main()
