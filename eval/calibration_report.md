# L-FDIE Calibration & Held-Out Evaluation Report

- **Dataset / Mode**: `external`
- **Held-out Test Samples**: `40`
- **Peak RAM (`tracemalloc`)**: `16.51 MB`
- **Mean CPU Time / Image**: `0.5159 s`

## 1. Held-Out Test Detection Metrics

| Metric | Value |
| :--- | ---: |
| Precision | 1.0000 |
| Recall | 0.2000 |
| F1 | 0.3333 |
| FPR | 0.0000 |
| FNR | 0.8000 |
| ROC-AUC | 0.6650 |
| PR-AUC | 0.7192 |

## 2. Localization Metrics (Ground-Truth Masks)

| Metric | Mean |
| :--- | ---: |
| IoU | 0.0214 |
| Dice | 0.0350 |
| Pixel Precision | 0.0615 |
| Pixel Recall | 0.0256 |

## 3. Ablation Study (Individual Signals vs. Fusion)

| Signal | F1 | FPR | ROC-AUC |
| :--- | ---: | ---: | ---: |
| **Calibrated Fusion** | **0.3333** | **0.0000** | **0.6650** |
| `ela_max_tile_z` | 0.0870 | 0.1000 | 0.4700 |
| `noise_outlier_count` | 0.1667 | 0.1000 | 0.0925 |
| `copymove_clusters` | 0.5517 | 0.0500 | 0.3875 |
| `dct_candidate_count` | 0.6667 | 1.0000 | 0.0000 |

## 4. Robustness Testing

| Perturbation | F1 | FPR | ROC-AUC |
| :--- | ---: | ---: | ---: |
| JPEG Q=90 | 0.2609 | 0.0000 | 0.6425 |
| JPEG Q=75 | 0.3333 | 0.0000 | 0.6525 |
| JPEG Q=50 | 0.2609 | 0.0000 | 0.6725 |
| Resize 75% | 0.1818 | 0.0000 | 0.7250 |
| Resize 50% | 0.0000 | 0.0000 | 0.6900 |
| Gaussian Blur (r=1.5) | 0.4828 | 0.1000 | 0.7425 |

## 5. Documented Limitations
- L-FDIE is a lightweight CPU-first forensic examination aid (`assessment: NOT_DETERMINED`), not a binary authenticity proof.
- Heavy JPEG recompression (`Q<=50`) and Gaussian blur attenuate high-frequency ELA and noise-residual cues.
- Copy-move detection relies on ORB keypoints and may miss smooth/low-texture cloned regions.
