# pgvector vs FAISS

Measured 2026-12-23 by `backend/src/scripts/parity.py`; raw numbers in `pgvector_vs_faiss.json`.

Apple M1, macOS 13.3. PostgreSQL 17.8 with pgvector 0.8.1, running in Docker's Linux VM on the same machine, while FAISS and the API run directly on macOS. The pgvector figures therefore include the cost of crossing into the VM.

Both search the same 14,873 SigLIP vectors exactly (no HNSW or other index), with the same 2,367 saved query embeddings.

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
| pgvector | 34.7 | 35.5 |

## `/search` end to end

250 requests per level after warmup, one server at a time, the same image each time (the method of `bench_latency.md`).

| concurrency | backend | p50 (ms) | p95 (ms) | req/s | failed |
|---|---|---|---|---|---|
| 1 | FAISS | 133 | 142 | 7.4 | 0 |
| 1 | pgvector | 206 | 220 | 4.9 | 0 |
| 4 | FAISS | 268 | 445 | 13.8 | 0 |
| 4 | pgvector | 318 | 433 | 12.3 | 0 |
| 8 | FAISS | 481 | 657 | 16.1 | 0 |
| 8 | pgvector | 535 | 663 | 14.8 | 0 |
| 16 | FAISS | 972 | 1191 | 16.1 | 0 |
| 16 | pgvector | 1077 | 1329 | 14.7 | 0 |
