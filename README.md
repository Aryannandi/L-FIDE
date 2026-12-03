# L-FDIE (v1.1.0)

**Lightweight Forensic Document & Image Examination Engine**

L-FDIE is a local-first, format-aware forensic examination workstation and Python engine built on FastAPI, OpenCV, Pillow, NumPy, and PyMuPDF. It inspects images and PDF documents read-only on derived copies in memory/temporary scratch paths, computes reproducible cryptographic and structural records, and surfaces deterministic measurements alongside experimental indicators for human examiners.

> **Forensic Scope (`NOT_DETERMINED`):** Every L-FDIE examination carries `assessment: "NOT_DETERMINED"`. Measurements (ELA residuals, entropy, edge density, spatial variance, FFT statistics) and experimental indicators (noise residual maps, ORB + patch-NCC copy-move clusters, 8×8 DCT alignment, PDF revision/consistency signals) are **supporting clues for human review only** — never standalone proof of authenticity or manipulation.

---

## Architecture Overview (v1.1.0)

### Processing Pipelines (`src/engine.py`)

Each analyzed file receives an `examination_record` with a UUID `examination_id`, UTC timestamp, `software_version`, SHA-256 digest, `size_bytes`, parameters, and per-processor execution status (`succeeded`, `failed`, or `skipped`).

- **JPEG Images (`.jpg`, `.jpeg`)**
  - SHA-256 & EXIF/image metadata (`src/processors/metadata.py`)
  - Shannon entropy & Canny edge density (`src/processors/entropy.py`)
  - Laplacian spatial variance (`src/processors/spatial.py`)
  - Error Level Analysis (ELA) residuals, tile z-scores, candidate regions, and heatmap (`src/processors/ela.py`)
  - Quantization-table & JPEG compression inspection (`src/processors/jpeg_forensics.py`)
  - Experimental 8×8 DCT alignment localization & overlay (`src/processors/localization.py`, `src/processors/heatmap.py`)
  - Experimental edge-masked Immerkaer noise residual inconsistency (`src/processors/image_forensics.py`)
  - Experimental ORB + patch-NCC copy-move clustering (`src/processors/image_forensics.py`)
  - 2D FFT log-magnitude spectrum & RGB/YCrCb channel statistics (`src/processors/image_forensics.py`)
  - Non-overclaiming evidence summary (`src/processors/evidence.py`)
- **Non-JPEG Images (`.png`, `.bmp`, `.tiff`, `.webp`)**
  - Metadata, Shannon entropy & edge density, Laplacian spatial variance, noise residual, copy-move clustering, 2D FFT & channel statistics, and evidence summary. (JPEG-specific processors are marked `skipped`.)
- **PDF Documents (`.pdf`)**
  - Page-by-page text, font, rendering, and statistical document consistency up to `MAX_PDF_PAGES` (`src/processors/pdf.py`, `src/processors/consistency.py`)
  - PDF container metadata (`src/processors/metadata.py`)
  - Deep read-only PDF structural/revision (`%%EOF`), font, and embedded-image inspection (`src/processors/pdf_forensics.py`)
  - Non-overclaiming evidence summary (`src/processors/evidence.py`)
- **Video Containers (`.mp4`, `.avi`, `.mov`, `.mkv`)**
  - Recorded with `status: "pipeline_pending"` (video frame analysis is not yet implemented).

### Key Modules

```text
lfide/
├── run_lfdie.bat                  # Windows one-command workstation launcher
├── requirements.txt               # Python dependencies
├── src/
│   ├── app.py                     # FastAPI server, upload validation, API routes & static UI host
│   ├── batch.py                   # CLI batch examination runner (summary.csv + manifest.json)
│   ├── config.py                  # Centralized .env configuration & safety limits
│   ├── engine.py                  # Format-aware analysis orchestrator
│   ├── launcher.py                # Cross-platform local workstation launcher
│   ├── logging_config.py          # Root/file logging setup
│   ├── observability.py           # Function tracing, redaction, safe summaries
│   ├── report.py                  # PyMuPDF PDF examination report builder
│   ├── storage.py                 # Local SQLite persistence (examinations/lfdie.db)
│   └── processors/
│       ├── compare.py             # Side-by-side two-image comparison
│       ├── consistency.py         # Multi-page PDF statistical consistency
│       ├── ela.py                 # Error Level Analysis
│       ├── entropy.py             # Shannon entropy & Canny edge density
│       ├── evidence.py            # Non-overclaiming evidence layer (NOT_DETERMINED)
│       ├── heatmap.py             # Region bounding-box overlay renderer
│       ├── image_forensics.py     # Noise residual, copy-move, 2D FFT & channel stats
│       ├── jpeg_forensics.py      # JPEG quantization & compression inspection
│       ├── localization.py        # Experimental 8x8 DCT alignment localization
│       ├── metadata.py            # SHA-256, image EXIF, and PDF metadata extraction
│       ├── pdf.py                 # Page-level PDF analysis
│       ├── pdf_forensics.py       # PDF revision, font & embedded-image forensics
│       └── spatial.py             # Laplacian spatial variance
├── static/
│   ├── index.html                 # Workstation UI (Single File + Compare Two Images + Batch Upload modes)
│   ├── app.js                     # Client-side examination, history & export workflow
│   └── styles.css                 # Workstation styling
├── eval/
│   ├── run_benchmark.py           # Controlled synthetic & external dataset benchmark harness
│   ├── README.md                  # Benchmark usage guide
│   ├── results.json               # Saved benchmark JSON results
│   └── benchmark_report.md        # Generated Markdown benchmark summary
└── tests/                         # Unit & API/pipeline tests
```

---

## Installation

```powershell
git clone <repository-url>
cd lfide
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

### Configuration & Safety Limits (`src/config.py`)

Defaults can be overridden via environment variables or a local `.env` file:

| Variable | Default | Description |
| :--- | :--- | :--- |
| `HOST` / `PORT` | `127.0.0.1` / `8000` | Server bind address and preferred port |
| `DEFAULT_ELA_QUALITY` | `90` | Default JPEG recompression quality for ELA (`1–100`) |
| `MAX_UPLOAD_SIZE_MB` | `25` | Maximum HTTP upload size in MB |
| `MAX_IMAGE_PIXELS` | `40000000` | Pillow decompression-bomb pixel ceiling |
| `MAX_PDF_PAGES` | `100` | Maximum PDF pages analyzed per document |
| `LFDIE_EXAMINATIONS_DIR` | `examinations/` | Directory for SQLite history (`lfdie.db`) |

---

## Logging & Function Tracing

Every application function is instrumented so you can see exactly which function ran and what it did:

- Python: each module has `LOG = get_logger(__name__)`, and every function has a `# TRACE:` comment plus `@log_call(LOG)`.
- Frontend: every function in `static/app.js` has a `// TRACE:` comment and emits an `ENTER` event to the browser DevTools console.

Python logs are written to the console and `logs/lfdie.log` with this format:

```text
timestamp | LEVEL | module | ENTER module.function args=...
timestamp | LEVEL | module | EXIT module.function ok duration_ms=... result=...
timestamp | LEVEL | module | ERROR module.function duration_ms=... type=... message=...
```

Expected 4xx validation failures appear as `EXPECTED-ERROR` without a stack trace. Unexpected exceptions include a full traceback.

| Variable | Default | Description |
| :--- | :--- | :--- |
| `LFDIE_LOG_LEVEL` | `INFO` | Root console/file log level (`DEBUG`, `INFO`, `WARNING`, `ERROR`) |
| `LFDIE_TRACE_LEVEL` | `INFO` | Function trace level; use `WARNING` to quiet traces or `DEBUG` for maximum detail |
| `LFDIE_LOG_DIR` | `logs` | Directory for the rotating `lfdie.log` file |

Browser traces are enabled by default. To disable them in DevTools, run:

```javascript
localStorage.setItem("LFDIE_DEBUG_LOGS", "0");
location.reload();
```

Re-enable with `localStorage.setItem("LFDIE_DEBUG_LOGS", "1")` and reload.

---

## Running the Local Workstation

### Option 1: One-Command Launcher (`run_lfdie.bat` / `src.launcher`)

On Windows, double-click `run_lfdie.bat` or run:

```powershell
.\run_lfdie.bat
```

Or launch directly via Python on any OS:

```powershell
.\.venv\Scripts\python.exe -m src.launcher
```

`src.launcher` verifies required Python packages, finds an available local port starting at `PORT`, starts Uvicorn (`src.app:app`), waits for `/health`, and opens the browser UI automatically.

### Option 2: Direct Uvicorn Server

```powershell
.\.venv\Scripts\uvicorn.exe src.app:app --host 127.0.0.1 --port 8000
```

Interactive OpenAPI documentation is available at `http://127.0.0.1:8000/docs`.

---

## HTTP API Endpoints

All API routes are exposed at root paths and under `/api/v1/...` aliases.

| Method & Path | Alias | Description |
| :--- | :--- | :--- |
| `GET /` | — | Serves the local workstation web UI (`static/index.html`) |
| `GET /health` | `/api/v1/health` | Returns `{"status": "healthy", "version": "1.1.0"}` |
| `POST /analyze` | `/api/v1/analyze` | Multipart upload (`file`, optional `ela_quality` `1–100`); validates magic/format & limits, runs `analyze_file`, persists to SQLite, returns JSON payload |
| `POST /compare` | `/api/v1/compare` | Multipart upload (`file_a`, `file_b` for JPG/PNG/BMP/TIFF/WebP); computes SHA-256 comparison, metadata diffs, pixel absdiff/PSNR, RGB histogram correlation, and visual diff maps |
| `GET /examinations` | `/api/v1/examinations` | Lists saved examination summaries (`?limit=50&q=...`) |
| `GET /examinations/{examination_id}` | `/api/v1/examinations/{examination_id}` | Retrieves a stored examination payload and examiner notes |
| `PATCH /examinations/{examination_id}/notes` | `/api/v1/examinations/{examination_id}/notes` | Saves human-authored `examiner_notes` to SQLite |
| `DELETE /examinations/{examination_id}` | `/api/v1/examinations/{examination_id}` | Deletes a stored examination record |
| `POST /export/pdf` | `/api/v1/export/pdf` | Generates and returns a downloadable PyMuPDF forensic report (`lfdie-report-<id>.pdf`) from `{"examination": ..., "examiner_notes": ...}` |

---

## Batch CLI Examination (`src.batch`)

Examine a directory of supported images and PDFs from the command line without modifying source files:

```powershell
.\.venv\Scripts\python.exe -m src.batch <input_dir> --output <out_dir> [--ela-quality 90] [--limit 50] [--recursive]
```

Outputs written to `<out_dir>`:
- `summary.csv` with columns:
  `filename, format, sha256, size_bytes, assessment, ela_mean, noise_outliers, copymove_clusters, status`
- `manifest.json` containing run metadata and per-file structured results with large base64 visualization strings stripped so the manifest remains lightweight.

Per-file failures (e.g., corrupted inputs) are isolated: errors are recorded with `status: "error"` while the batch continues.

---

## Benchmarking & Evaluation (`eval/run_benchmark.py`)

Run the reproducible synthetic tamper benchmark (copy-move, noise splice, blur retouch, and JPEG `Q=75` recompression robustness with ground-truth masks):

```powershell
.\.venv\Scripts\python.exe eval\run_benchmark.py
```

Or evaluate an external labeled dataset:

```powershell
.\.venv\Scripts\python.exe eval\run_benchmark.py `
  --authentic-dir path\to\authentic `
  --tampered-dir path\to\tampered `
  --mask-dir path\to\ground_truth_masks
```

Reports image-level classification metrics (Precision, Recall, F1, FPR, FNR), localization IoU/Dice, processing latency, and peak `tracemalloc` memory to `eval/results.json` and `eval/benchmark_report.md`.

---

## Testing

Run the automated test suite:

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

Deterministic fixtures live in `tests/inputs/` and are version-controlled. If a clone is missing them, `tests/fixtures.py` regenerates them automatically on first import, so a fresh clone needs no external dataset to run the tests.

---

## Repository Hygiene / Local-Only Files

Only L-FDIE code, docs, tests, and benchmark metadata should be committed. The following are local-only and intentionally not tracked by git:

- `.gitignore` (keep your own ignore rules locally; do not upload it)
- `template.py`
- `opencode.jsonc`
- `.agents/`
- `.github/skills/`
- `davinci-resolve-mcp/`
- `.env`
- `logs/`
- `examinations/`
- `temp/` and `tests/temp/`
- `data/*` except `data/README.md` and `data/NOTICE.md`

Non-L-FDIE skills, agent rules, and local tooling should not be added to this repository.

---

## Limitations & Responsible Use

- L-FDIE does **not** make automated authenticity or forgery determinations (`assessment` is always `NOT_DETERMINED`).
- High ELA residuals, entropy, edge density, spatial variance, noise outliers, copy-move clusters, or PDF structural differences can all occur in benign workflows (re-saving, compression, textured/sky regions, repetitive patterns, or PDF signing/merging).
- All experimental indicators require validation against representative datasets and qualified human review before drawing conclusions.
