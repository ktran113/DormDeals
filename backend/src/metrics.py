"""
Retrieval metrics, kept apart from evaluate.py so they can be tested without
loading a model.
"""


def metrics(rows, k):
    """rows: one dict per query, "rank" being the 1-based position of the correct
    product in the top k, or None if it was not there. MRR is therefore MRR@k."""
    ranks = [r["rank"] for r in rows]
    out = {"n": len(rows), "MRR": sum(1.0 / r for r in ranks if r) / len(ranks)}
    for cut in sorted({1, 5, k}):
        out[f"recall@{cut}"] = sum(1 for r in ranks if r and r <= cut) / len(ranks)
    return out
