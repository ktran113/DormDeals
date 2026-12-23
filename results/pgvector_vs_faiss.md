# pgvector vs FAISS

Measured 2026-12-23 by `backend/src/scripts/parity.py`; raw numbers in `pgvector_vs_faiss.json`.

Apple M1, macOS 13.3. PostgreSQL 17.8 with pgvector 0.8.1, running in Docker's Linux VM on the same machine, while FAISS and the API run directly on macOS. The pgvector figures therefore include the cost of crossing into the VM. The VM has 4 CPUs and 3.8 GB of memory.

Both search the same 14,873 SigLIP vectors exactly (no HNSW or other index), with the same 2,367 saved query embeddings. The vector column is stored inline (STORAGE PLAIN).

## Top-10 agreement

| result | queries |
|---|---|
| same products in the same order | 2,331 |
| differ only among equal scores (within 1e-06) | 36 |
| differ otherwise | 0 |

## Retrieval quality

| metric | FAISS | pgvector |
|---|---|---|
| recall@1 | 0.522 | 0.522 |
| recall@5 | 0.690 | 0.691 |
| recall@10 | 0.740 | 0.740 |
| MRR | 0.594 | 0.594 |

## Vector search alone

One query at a time, from Python, no model and no HTTP.

| backend | p50 (ms) | p95 (ms) |
|---|---|---|
| FAISS | 0.9 | 1.0 |
| pgvector | 14.1 | 15.7 |

## `/search` end to end

250 requests per level after warmup, one server at a time, the same image each time (the method of `bench_latency.md`).

| concurrency | backend | p50 (ms) | p95 (ms) | req/s | failed |
|---|---|---|---|---|---|
| 1 | FAISS | 139 | 157 | 7.0 | 0 |
| 1 | pgvector | 167 | 177 | 6.0 | 0 |
| 4 | FAISS | 281 | 446 | 13.5 | 0 |
| 4 | pgvector | 300 | 443 | 12.8 | 0 |
| 8 | FAISS | 485 | 657 | 16.0 | 0 |
| 8 | pgvector | 522 | 697 | 14.8 | 0 |
| 16 | FAISS | 971 | 1218 | 16.1 | 0 |
| 16 | pgvector | 1042 | 1257 | 15.1 | 0 |

## Storing the vectors inline

The first run left the column at Postgres's default, which moves values this large out of the table (TOAST), so each scan fetched every vector separately. Raw numbers in `pgvector_vs_faiss_toast.json`.

| pgvector | default storage | inline |
|---|---|---|
| vector search alone, p50 (ms) | 34.7 | 14.1 |
| vector search alone, p95 (ms) | 35.5 | 15.7 |
| `/search` p95 at 1 (ms) | 220 | 177 |
| `/search` p95 at 4 (ms) | 433 | 443 |
| `/search` p95 at 8 (ms) | 663 | 697 |
| `/search` p95 at 16 (ms) | 1329 | 1257 |

## Reading this

pgvector is slower than FAISS. Most of `/search` is the model, so the gap is much smaller end to end than for the vector search alone. In exchange a product is searchable as soon as its row is committed, there is no index file to rebuild or ship, and products, vectors and accounts are in one database. The scan is still linear, so it grows with the catalog.

Recall can differ in the third decimal although no score differs: products with identical images tie, and the two backends order them differently.

Each figure is from a single run on a laptop with other programs open, so small differences between rows may be noise. Postgres was on the same machine: the network time to a managed database is not measured.
