# L-FDIE Benchmark Evaluation Report

- Samples evaluated: **30** (authentic: 10, tampered: 20)
- Mean processing time: **5177.37 ms / image**
- Peak traced memory: **247.13 MB**

## Signal Ablation (Image-Level Flagging)

| Signal | Precision | Recall | F1 | FPR | FNR |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `ela_local_tile` | 0.8125 | 0.6500 | 0.7222 | 0.3000 | 0.3500 |
| `noise_outlier_ge_1` | 0.9000 | 0.4500 | 0.6000 | 0.1000 | 0.5500 |
| `copymove_cluster_ge_1` | 0.7500 | 0.3000 | 0.4286 | 0.2000 | 0.7000 |
| `dct_candidate_ge_1` | 1.0000 | 0.2000 | 0.3333 | 0.0000 | 0.8000 |
| `multi_signal_consensus` | 0.8750 | 0.7000 | 0.7778 | 0.2000 | 0.3000 |

## Localization Against Ground-Truth Masks

| Method | Samples | Mean IoU | Mean Dice | Pixel Precision | Pixel Recall |
| :--- | ---: | ---: | ---: | ---: | ---: |
| `ela_local_tile` | 20 | 0.1155 | 0.1604 | 0.4530 | 0.1286 |
| `noise_residual` | 20 | 0.1468 | 0.2092 | 0.2965 | 0.2178 |
| `dct_localization` | 20 | 0.0711 | 0.0891 | 0.1431 | 0.0724 |
