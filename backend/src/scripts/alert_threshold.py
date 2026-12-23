"""
Chooses how similar a new listing must be to a saved search to send an alert.

THE RULE, fixed before the scores were first looked at:

1. Each held-out query photo (the ones evaluate.py scored) is paired with the
   indexed catalog photo of its own product (a match) and of every other product
   in the same half (not a match).
2. Products are split into two halves at random, with seed 29.
3. On the first half only, take the lowest threshold at which at most 1 in
   10,000 non-matching pairs scores at or above it, rounded up to 4 decimals.
4. Report precision and recall at that threshold on the second half. Do not
   change the threshold after seeing them.

Precision depends on how many unrelated listings there are for each real match,
which is unknown, so it is computed for stated ratios from the measured recall
and false-alert rate.

    python scripts/alert_threshold.py

Reads backend/data/ and writes nothing there. Writes results/alert_threshold.md,
.json (raw output) and .png.
"""

import json
import math
import random
import sqlite3
import sys
from datetime import date
from pathlib import Path

import matplotlib
import numpy as np

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402

sys.path.insert(0, str(Path(__file__).parent.parent))  #allow flat imports from src/
sys.path.insert(0, str(Path(__file__).parent))

from product_type import product_type  # noqa: E402

ROOT = Path(__file__).resolve().parents[3]
DATA_DIR = ROOT / "backend" / "data"
RESULTS_DIR = ROOT / "results"

SEED = 29
TARGET = 1e-4  #false alerts per non-matching pair
OTHER_TARGETS = (1e-2, 1e-3, 1e-4, 1e-5)
RATIOS = (1, 100, 1000)  #non-matching listings per matching one
BINS = np.linspace(-0.2, 1.0, 121)


def choose_threshold(negatives, target):
    """The lowest 4-decimal threshold that at most `target` of negatives reach."""
    allowed = int(target * len(negatives))
    #the highest score that must stay below the threshold
    highest_below = np.partition(negatives, len(negatives) - allowed - 1)[-allowed - 1]
    return (math.floor(float(highest_below) * 10_000) + 1) / 10_000


def precision(recall, false_rate, ratio):
    found = recall + ratio * false_rate
    return recall / found if found else None


def load():
    """(queries, catalog vectors, titles), row i of each being one product."""
    saved = np.load(DATA_DIR / "eval_query_embeddings_siglip.npz")
    #mode=ro: this must not touch the database file
    db = sqlite3.connect(f"file:{DATA_DIR / 'dorm_deals.db'}?mode=ro", uri=True)
    rows = {pid: (title, blob) for pid, title, blob in db.execute(
        "SELECT id, title, embedding_siglip FROM products WHERE length(embedding_siglip) > 0")}
    db.close()
    ids = [int(i) for i in saved["product_ids"]]
    assert len(set(ids)) == len(ids), "one query per product is assumed"
    keep = [n for n, pid in enumerate(ids) if pid in rows]
    queries = saved["vectors"][keep].astype(np.float32)
    catalog = np.stack([np.frombuffer(rows[ids[n]][1], dtype=np.float32) for n in keep])
    titles = [rows[ids[n]][0] for n in keep]
    return queries, catalog, titles, len(ids) - len(keep)


def pairs(queries, catalog, titles, members):
    """Scores of the matching, non-matching and same-type non-matching pairs."""
    scores = queries[members] @ catalog[members].T
    other = ~np.eye(len(members), dtype=bool)
    kinds = [product_type(titles[i]) for i in members]
    same_type = np.array([[a is not None and a == b for b in kinds] for a in kinds])
    return scores.diagonal(), scores[other], scores[other & same_type]


def rates(positives, negatives, same_type, threshold):
    true_alerts = int((positives >= threshold).sum())
    false_alerts = int((negatives >= threshold).sum())
    hard = int((same_type >= threshold).sum())
    recall = true_alerts / len(positives)
    false_rate = false_alerts / len(negatives)
    return {"threshold": threshold,
            "matching_pairs": len(positives), "true_alerts": true_alerts,
            "non_matching_pairs": len(negatives), "false_alerts": false_alerts,
            "recall": recall, "false_alert_rate": false_rate,
            "precision": {str(r): precision(recall, false_rate, r) for r in RATIOS},
            "same_type_pairs": len(same_type), "same_type_false_alerts": hard,
            "same_type_false_alert_rate": hard / len(same_type) if len(same_type) else None}


def plot(positives, negatives, threshold):
    fig, ax = plt.subplots(figsize=(8, 4.5))
    ax.hist(negatives, BINS, density=True, alpha=0.6, label="different products")
    ax.hist(positives, BINS, density=True, alpha=0.6, label="same product")
    ax.axvline(threshold, color="black", linestyle="--", label=f"threshold {threshold}")
    ax.set_yscale("log")
    ax.set_xlabel("cosine similarity (SigLIP)")
    ax.set_ylabel("density, log scale")
    ax.set_title("Held-out photo against catalog photo, second half")
    ax.legend()
    fig.tight_layout()
    fig.savefig(RESULTS_DIR / "alert_threshold.png", dpi=120)


def percent(value):
    return "n/a" if value is None else f"{value:.4f}"


def report(out):
    test, choose = out["test"], out["choosing"]
    ci = 1.96 * math.sqrt(test["recall"] * (1 - test["recall"]) / test["matching_pairs"])
    lines = [
        "# Alert match threshold", "",
        f"**Threshold: {out['threshold']}** cosine similarity (SigLIP base/16). A new "
        "listing alerts a saved search when it scores at least this.", "",
        f"Measured {out['date']} by `backend/src/scripts/alert_threshold.py`; raw output "
        "in [alert_threshold.json](alert_threshold.json).", "",
        "## Rule, fixed before the run", "",
        f"Products were split in half at random (seed {out['seed']}). The threshold is the "
        "lowest one, rounded up to 4 decimals, at which at most "
        f"{out['target']:.2%} of the first half's non-matching pairs score as high. "
        "Everything under *Second half* was not used to choose it.", "",
        "A matching pair is a held-out listing photo and the indexed catalog photo of the "
        "same product. A non-matching pair is that photo and another product's, from the "
        "same half.", "",
        "## Second half", "",
        "| measure | value |", "|---|---|",
        f"| matching pairs | {test['matching_pairs']:,} |",
        f"| non-matching pairs | {test['non_matching_pairs']:,} |",
        f"| recall (matches that would alert) | {percent(test['recall'])} "
        f"({test['true_alerts']:,}; 95% CI ±{ci:.3f}) |",
        f"| false-alert rate (non-matches that would alert) | "
        f"{test['false_alert_rate']:.6f} ({test['false_alerts']:,}) |",
        f"| false-alert rate, same-type products only | "
        f"{percent(test['same_type_false_alert_rate'])} "
        f"({test['same_type_false_alerts']:,} of {test['same_type_pairs']:,}) |",
        "",
        "Precision depends on how many unrelated listings there are for each real match. "
        "That is not known, so these ratios are assumptions; the precision follows from "
        "the recall and false-alert rate above.", "",
        "| unrelated listings per match (assumed) | precision |", "|---|---|",
        *[f"| {r} | {percent(test['precision'][str(r)])} |" for r in RATIOS], "",
        "![similarity of matching and non-matching pairs](alert_threshold.png)", "",
        "## Other targets", "",
        "For comparison only; the target was not changed after the run. Each threshold is "
        "chosen on the first half and measured on the second.", "",
        "| target false-alert rate | threshold | recall | false-alert rate |",
        "|---|---|---|---|",
        *[f"| {float(t):.3%} | {x['threshold']} | {percent(x['recall'])} | "
          f"{x['false_alert_rate']:.6f} |" for t, x in out["other_targets"].items()], "",
        f"On the first half, the chosen threshold gave recall {percent(choose['recall'])} "
        f"and false-alert rate {choose['false_alert_rate']:.6f} over "
        f"{choose['matching_pairs']:,} matching and {choose['non_matching_pairs']:,} "
        "non-matching pairs.", "",
        "## Limits", "",
        "- **Amazon photos may not represent student photos.** Both sides of every pair are "
        "from Amazon listings. A student's phone photo of a used item, in a cluttered room "
        "and bad light, may score quite differently. No student photos have been measured.",
        "- A match here means the same product. Someone may be glad of an alert for a "
        "similar item, which counts here as false.",
        "- The queries are the ones evaluate.py kept: listing graphics and near-duplicates "
        "of the indexed photo were removed.",
        f"- {out['queries_without_vector']} queries were left out because their product "
        "has no catalog vector.",
    ]
    return "\n".join(lines) + "\n"


def main():
    queries, catalog, titles, missing = load()
    order = list(range(len(titles)))
    random.Random(SEED).shuffle(order)
    first, second = order[:len(order) // 2], order[len(order) // 2:]

    choosing = pairs(queries, catalog, titles, first)
    testing = pairs(queries, catalog, titles, second)
    threshold = choose_threshold(choosing[1], TARGET)
    out = {
        "date": date.today().isoformat(), "seed": SEED, "target": TARGET,
        "threshold": threshold, "queries_without_vector": missing,
        "choosing": rates(*choosing, threshold),
        "test": rates(*testing, threshold),
        "other_targets": {str(t): rates(*testing, choose_threshold(choosing[1], t))
                          for t in OTHER_TARGETS},
        "histogram": {"bin_edges": [round(float(b), 3) for b in BINS],
                      "matching": np.histogram(testing[0], BINS)[0].tolist(),
                      "non_matching": np.histogram(testing[1], BINS)[0].tolist()},
    }
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "alert_threshold.json").write_text(json.dumps(out, indent=1) + "\n")
    text = report(out)
    (RESULTS_DIR / "alert_threshold.md").write_text(text)
    plot(testing[0], testing[1], threshold)
    print(text)


if __name__ == "__main__":
    main()
