# L-FDIE Benchmark & Evaluation Suite

Run the built-in controlled synthetic tamper benchmark (copy-move, noise splice, and JPEG Q=75 recompression robustness with ground-truth pixel masks):

```powershell
.\.venv\Scripts\python.exe eval\run_benchmark.py
```

Evaluate an external dataset (such as CASIA v2.0 or Columbia Uncompressed):

```powershell
.\.venv\Scripts\python.exe eval\run_benchmark.py `
  --authentic-dir path\to\authentic `
  --tampered-dir path\to\tampered `
  --mask-dir path\to\ground_truth_masks
```

Outputs are saved to `eval/results.json` and `eval/benchmark_report.md`.
