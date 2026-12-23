"""
Retrieval metrics, kept apart from evaluate.py so they can be tested without
loading a model.
"""


def rank_hits(positions, id_map, product_id):
    """Turn one query's FAISS positions into product ids, and find the rank of
    the correct one: 1-based, or None if it is not among them. -1 is padding."""
    hits = [int(id_map[p]) for p in positions if p != -1]
    return hits, hits.index(product_id) + 1 if product_id in hits else None


def metrics(rows, k):
    """rows: one dict per query, "rank" being the 1-based position of the correct
    product in the top k, or None if it was not there. MRR is therefore MRR@k."""
    ranks = [r["rank"] for r in rows]
    out = {"n": len(rows), "MRR": sum(1.0 / r for r in ranks if r) / len(ranks)}
    for cut in sorted({1, 5, k}):
        out[f"recall@{cut}"] = sum(1 for r in ranks if r and r <= cut) / len(ranks)
    return out
