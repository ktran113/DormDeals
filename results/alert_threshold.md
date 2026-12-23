# Alert match threshold

**Threshold: 0.825** cosine similarity (SigLIP base/16). A new listing alerts a saved search when it scores at least this.

Measured 2026-12-23 by `backend/src/scripts/alert_threshold.py`; raw output in [alert_threshold.json](alert_threshold.json).

## Rule, fixed before the run

Products were split in half at random (seed 29). The threshold is the lowest one, rounded up to 4 decimals, at which at most 0.01% of the first half's non-matching pairs score as high. Everything under *Second half* was not used to choose it.

A matching pair is a held-out listing photo and the indexed catalog photo of the same product. A non-matching pair is that photo and another product's, from the same half.

## Second half

| measure | value |
|---|---|
| matching pairs | 1,183 |
| non-matching pairs | 1,398,306 |
| recall (matches that would alert) | 0.3457 (409; 95% CI ±0.027) |
| false-alert rate (non-matches that would alert) | 0.000085 (119) |
| false-alert rate, same-type products only | 0.0026 (49 of 19,110) |

Precision depends on how many unrelated listings there are for each real match. That is not known, so these ratios are assumptions; the precision follows from the recall and false-alert rate above.

| unrelated listings per match (assumed) | precision |
|---|---|
| 1 | 0.9998 |
| 100 | 0.9760 |
| 1000 | 0.8025 |

![similarity of matching and non-matching pairs](alert_threshold.png)

## Other targets

For comparison only; the target was not changed after the run. Each threshold is chosen on the first half and measured on the second.

| target false-alert rate | threshold | recall | false-alert rate |
|---|---|---|---|
| 1.000% | 0.647 | 0.8183 | 0.010565 |
| 0.100% | 0.7369 | 0.6272 | 0.001060 |
| 0.010% | 0.825 | 0.3457 | 0.000085 |
| 0.001% | 0.885 | 0.1606 | 0.000011 |

On the first half, the chosen threshold gave recall 0.3948 and false-alert rate 0.000099 over 1,183 matching and 1,398,306 non-matching pairs.

## Limits

- **Amazon photos may not represent student photos.** Both sides of every pair are from Amazon listings. A student's phone photo of a used item, in a cluttered room and bad light, may score quite differently. No student photos have been measured.
- A match here means the same product. Someone may be glad of an alert for a similar item, which counts here as false.
- The queries are the ones evaluate.py kept: listing graphics and near-duplicates of the indexed photo were removed.
- Queries left out because their product has no catalog vector: 1.
