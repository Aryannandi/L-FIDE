# Local benchmark data

`data/` holds large external benchmark datasets and generated manifests. These files are intentionally **not version-controlled**.

Use `python eval/prepare_dataset.py --help` to prepare a dataset layout, and see `NOTICE.md` for third-party dataset terms.

The automated test suite does not require this directory; it uses the deterministic fixtures in `tests/inputs/`.
