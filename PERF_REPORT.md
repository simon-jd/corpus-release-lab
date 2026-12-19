# Exact cross-split review

A full review of the frozen PAWS-Wiki sample fell from **1.821 s to 10.98 ms** at the median, about **166×**. All 26 review records, scores, actions and ordering were identical. The scope is the in-process cross-split diagnostic. Release publication, human review and model accuracy are separate.

## Reproduce

From a full clone, run the following command once per new output path.

```sh
uv run --python 3.12 --extra test python scripts/replay_review.py 82c2a826db56a407cdd5721725d4f9d4c3d654c1 74426953d73213098f282c38bfa706997d5c672a --output .run/review.json
```

The [paired observations](evidence/review-replay.json) include SHA-256 fingerprints, CPU times, RSS, profiles and immutable revisions. On macOS 27.0.1 (26A434), Apple M3 Pro (6 performance and 6 efficiency cores, 36 GB), CPython 3.12.14 (Clang 22.1.3), DuckDB 1.5.5 and PyArrow 25.0.1, one worker handled one complete review at a time. Each fresh process warmed on 80 records, timed the full public fixture and checked for mutations and state leakage after timing. Six pairs alternated execution order, with separate 0.5 ms stack sampling passes.

| Metric | Before `82c2a82` | After `7442695` |
| --- | ---: | ---: |
| Median whole review (ms) | 1,820.50 | 10.98 |
| Sample SD (ms) | 62.98 | 0.25 |
| P50, nearest rank (ms) | 1,810.10 | 10.98 |
| P95 / P99 / P99.9 (ms) | 1,957.11 | 11.44 |
| Input records/s, pooled | 435.58 | 72,226.16 |
| Median process CPU (ms) | 1,816.60 | 10.98 |
| Median process peak RSS (MiB) | 63.4 | 66.7 |

All six pairs improved (two-sided exact paired sign test, p = 0.03125 assuming independent pairs). P95 through P99.9 are the same observed maximum with six jobs. More samples are needed to characterize rare delays.

## Why this worked

The previous implementation re-tokenized both texts for each of 160,000 eligible comparisons. Shingling and text normalization occupied 3,088 of 3,790 baseline samples (81.5%). The frozen fixture contains 400 labeled pairs, with the first and second sentences placed on opposite sides of a constructed review split. This creates a reproducible overlap workload, independent of the original validation and test labels.

A request-local inverted index now visits each text once, records each distinct trigram once per text and counts exact intersections. Only 930 cross-side pairs share a trigram. All others have zero Jaccard overlap and cannot meet the default 0.8 threshold. The union size follows from the two cardinalities and their intersection. At threshold zero the code explicitly considers every cross-side pair, including empty documents. It sorts candidates by original position and preserves the review-only action.

The trade-off is 13,530 posting entries across 8,976 distinct trigrams and roughly 3.3 MiB more peak RSS. Dense repeated text can still require quadratic work. The 2,000-record limit remains. The candidate profile has only 22 samples, too few to estimate its next bottleneck accurately.

## Correctness and failure cases

All 46 tests passed locally. The differential tests compare exhaustive scoring across three widths and four thresholds, including Unicode, repeated tokens and disjoint or empty documents. They also exercise duplicate IDs, invalid widths, the 2,000-record dense case and overflow rejection. The frozen human-label evaluation matched the committed JSON byte for byte.

```sh
uv run --python 3.12 --extra test python -m pytest -q
uv run --python 3.12 --extra test python scripts/evaluate_near_duplicates.py --from-fixture --output .run/quality.json
cmp evidence/near-duplicates.json .run/quality.json
```
