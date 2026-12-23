# DormDeals

[![ci](https://github.com/ktran113/DormDeals/actions/workflows/ci.yml/badge.svg)](https://github.com/ktran113/DormDeals/actions/workflows/ci.yml)
[![health](https://github.com/ktran113/DormDeals/actions/workflows/health.yml/badge.svg)](https://github.com/ktran113/DormDeals/actions/workflows/health.yml)

**Live demo: https://dorm-deals-six.vercel.app** (no account needed). The
backend sleeps when idle, so the first search after a quiet spell is slower:
12.61 s in one measurement, against under 1 s warm
([results/cold_start.md](results/cold_start.md)).

Visual search for dorm essentials. Upload a photo of any item and get visually
similar products from a catalog of 14,873 searchable items, ranked by SigLIP
embedding similarity.

![DormDeals search results](docs/demo.png)

*A real query. The leftmost image is a held-out listing photo the index never
saw; the five to its right are what came back, with cosine scores. Rank 1 is
the correct product, and all five results are AirPods cases.*

*The same query under CLIP returned the correct product followed by a
kids' alarm clock, a mouse jiggler and a pack of animal-topped gel pens — items
matched on colour and silhouette rather than on what they are. That difference
is what the same-type rate below measures: 0.610 for CLIP against 0.866 for
SigLIP.*

## How it works

Products are embedded once, offline, into a 768-dimension SigLIP space and
stored as raw bytes on the product row. A FAISS index is built from those bytes as a
derived artifact, so the database stays the single source of truth. At query
time the uploaded photo goes through the exact same encoder, and an
inner-product search over L2-normalised vectors gives cosine similarity.

```mermaid
flowchart LR
    subgraph offline["Offline pipeline"]
        A["Amazon Reviews 2023<br/>metadata stream"] --> B["download_products.py<br/>keyword + category filter"]
        B --> C[("SQLite<br/>products")]
        C --> D["embedding<br/>SigLIP base/16"]
        D --> C
        C --> E["build_index.py"]
        E --> F[("FAISS IndexFlatIP<br/>14,873 x 768")]
    end
    subgraph online["Request path"]
        G["Browser<br/>photo upload"] -->|"POST /search"| H["FastAPI"]
        H --> I["SigLIP embed<br/>(threadpool)"]
        I --> F
        F -->|"top-k positions"| J["id_map.npy<br/>position to product id"]
        J --> C
        C -->|"single IN query"| K["ranked results"]
        K --> G
    end
```

## Results

SigLIP base/16, the encoder that serves `/search`, measured on 2,367 held-out
listing images, one per product, against the 14,873-vector index
([results/eval_siglip.md](results/eval_siglip.md)). See the methodology below —
the sampling and filtering matter for reading these.

**Exact-product retrieval** — did the one correct ASIN come back?

| metric | value |
|---|---|
| recall@1 | 0.522 |
| recall@5 | 0.690 (95% CI ±1.9) |
| recall@10 | 0.740 |
| MRR@10 | 0.594 |

**Relevance** — were the results the same kind of thing? Scored against
drawing five products at random from the same index, because a same-type rate
means nothing without knowing what chance already gives.

| metric | retrieved | random | lift |
|---|---|---|---|
| at least one same-type item in top 5 | **0.866** | 0.071 | **12.1x** |
| mean same-type fraction of top 5 | **0.451** | 0.015 | **29.5x** |

Exact-ASIN recall is the harder and less representative number: the catalog
holds hundreds of near-identical black office chairs and white binders, and a
user asking for "a lamp like this one" is well served by a different lamp that
recall scores as a miss. It is reported because it is unambiguous, not because
it is the task.

### How retrieval was measured

Each Amazon listing carries several images. The ingest pipeline embeds exactly
one of them per product — in practice the MAIN catalog shot — and discards the
rest. Those discarded images are the evaluation set: they show the same
product, they were never embedded, and the correct answer is known, since it is
the ASIN they came from. That makes them a held-out set with free labels, and
avoids the circularity of querying an index with an image already inside it.

Two filters keep the measurement honest:

- **Listing graphics are excluded.** A large share of alternate listing images
  are infographics, spec diagrams and advertising banners rather than product
  photography. Retrieving a product from a text banner is not the task this
  system performs, so those queries are dropped by a zero-shot image-type
  classifier before scoring.
- **Near-duplicates are excluded.** Some alternate images are the indexed photo
  re-cropped. Any query scoring above 0.98 cosine against its own indexed
  vector is dropped, so the score cannot be inflated by trivially retrieving the
  same picture.

Queries are sampled one per product, so no product contributes twice and the
trials stay independent.

## Encoder comparison: CLIP vs SigLIP

The first version of this project used CLIP ViT-B/32. The catalog was embedded
a second time with SigLIP and scored on the identical
query set — same sample, same seed, same filters. Filtering and the
near-duplicate guard always run on CLIP precisely so that swapping the
retrieval encoder cannot change which queries are in the eval set; both runs
report the same n, the same 1,582 graphics dropped and the same 51
near-duplicates, which confirms it held.

| metric | CLIP ViT-B/32 | SigLIP base/16 | change |
|---|---|---|---|
| recall@1 | 0.221 | **0.522** | +30.1 pts |
| recall@5 | 0.327 | **0.690** | +36.3 pts |
| recall@10 | 0.380 | **0.740** | +36.0 pts |
| MRR@10 | 0.269 | **0.594** | +32.5 pts |
| same-type item in top 5 | 0.610 | **0.866** | +25.6 pts |
| mean same-type fraction | 0.251 | **0.451** | +20.0 pts |

The CLIP figures come from [results/eval_clip.md](results/eval_clip.md). Its
same-type results are 8.5x and 16.4x what random draws give.

SigLIP more than doubles recall@5. A jump that size deserves a leakage check,
since the guard measures self-similarity in CLIP space and a query could in
principle be a near-copy in SigLIP space without being one in CLIP space. A
one-off check on 250 queries found SigLIP self-similarity against the indexed
image peaking at 0.976, under the 0.98 threshold. No script or output for that
check is in the repo, so treat it as unverified.

**SigLIP now serves `/search`.** It is not free: SigLIP base/16 reads 196
patches per image against CLIP ViT-B/32's 49, roughly 4x the per-image compute,
and its 768-dim vectors make the index 50% larger. End-to-end p50 at one
request went from 60 ms to 134 ms, and peak throughput from ~27 req/s to ~16.
(The CLIP-era figures are in git history, in `results/bench_latency.md` at
commit `b79f322`.) The accuracy is worth it here — this is a search engine, and
returning the right product twice as often matters more than the added latency —
but it is a trade, not an upgrade.

Two caveats. The SigLIP index holds 14,873 vectors against CLIP's 14,877,
because four product images failed to fetch during embedding; if one of those
four is a query's answer it is an automatic miss for SigLIP, which at 0.03% of
the catalog cannot move the result. And both encoders are frozen — neither was
fine-tuned on this catalog.

## Latency

`/search` measured against the endpoint as it stood before optimisation, which
ran the encoder inline in an `async def` and issued one database query per
result. Both builds in the table ran SigLIP, so it isolates the endpoint change.
The header of [results/bench_latency.md](results/bench_latency.md) still says
CLIP; that wording is out of date. The figures predate the upload checks added
since, and have not been re-measured. Both builds were benchmarked sequentially on the same machine, 250 requests per
level, so they never competed for cores.

| concurrency | baseline p95 | current p95 | baseline req/s | current req/s |
|---|---|---|---|---|
| 1 | 124 ms | 145 ms | 8.8 | 7.4 |
| 4 | 738 ms | 434 ms | 7.9 | 14.3 |
| 8 | 1002 ms | 682 ms | 8.6 | 16.1 |
| 16 | 3462 ms | **1231 ms** | 7.5 | **15.9** |

At one concurrent request the optimized build is **17% slower**, and that is
the honest cost of pinning inference to a single thread: one request can no
longer spread across four cores. From four concurrent requests upward it wins
by 32-64%, and throughput roughly doubles. A server is judged on the second
case, so the trade is deliberate — but it is a trade.

The throughput column is the clearer signal. Baseline throughput is flat at
~8 req/s however many clients arrive, because a CPU-bound forward pass on the
event loop serialises everything behind it — additional concurrency buys
nothing and only lengthens the queue. Moving inference to a threadpool lets
throughput scale to ~16 req/s and hold, and the p95 gap widens monotonically
with load: -17%, 41%, 32%, 64%.

**Sweeping concurrency mattered.** An earlier version of the fix looked good at
one request and was 4.5x *worse* at sixteen — p95 of 7.8s against the
baseline's. torch defaults to 4 intra-op threads here, so sixteen
concurrent inferences in a threadpool put up to 64 compute threads on 8 cores
and the machine thrashed. Pinning inference to one thread per request, so
parallelism happens across requests rather than inside them, produced the table
above. A single-request benchmark would have reported a clean win and shipped
the regression. (The 7.8 s figure is recorded in the message of commit
`b79f322`; no raw output for that run was saved.)

## Postgres and pgvector

The API searches with FAISS over SQLite by default, and with pgvector when
`DATABASE_URL` is a `postgresql://` URL. On Postgres a product is searchable as
soon as its row is committed, with no index file. The live demo still runs
FAISS and SQLite; no managed database has been set up yet.

Both were compared on the same machine, the same 14,873 vectors and the 2,367
saved evaluation queries
([results/pgvector_vs_faiss.md](results/pgvector_vs_faiss.md)). The top 10 were
identical for 2,331 queries. The other 36 differed only among equally scored
items: in 18 a different one of them made the top 10, and in 18 only their order
changed. Postgres ran in Docker's VM (4 CPUs, 3.8 GB) on an 8 GB laptop. Each
figure comes from a single run, and the network time to a managed database has
not been measured.

| | FAISS | pgvector |
|---|---|---|
| recall@5 | 0.690 | 0.691 |
| MRR@10 | 0.594 | 0.594 |
| vector search alone, p50 | 0.9 ms | 14.1 ms |
| `/search` p95, 1 request | 157 ms | 177 ms |
| `/search` p95, 16 concurrent | 1218 ms | 1257 ms |
| throughput, 16 concurrent | 16.1 req/s | 15.1 req/s |

pgvector is slower. It is used anyway for new items becoming searchable at once
and for keeping products, vectors and accounts in one database. The vectors are
stored inline (`STORAGE PLAIN`): with Postgres's default, which moves them out of
the table, the search alone took 34.7 ms.

### Running on Postgres

```bash
export POSTGRES_PASSWORD=$(openssl rand -hex 16)   # keep it: it is set on first start
docker compose up -d
export DATABASE_URL=postgresql://dormdeals:$POSTGRES_PASSWORD@127.0.0.1:5432/dormdeals

cd backend/src
alembic upgrade head               # create the schema
python scripts/import_sqlite.py    # copy the catalog from SQLite; safe to rerun
uvicorn main:app --reload
```

The import copies products and SigLIP vectors, not user accounts, and only reads
the SQLite file. Choosing a hosted database:
[deploy/DATABASE.md](deploy/DATABASE.md).

The data pipeline below writes to SQLite. The app and the scripts also read
`DATABASE_URL` from `.env`, so before running the pipeline, make sure it is set
neither in your shell (`unset DATABASE_URL`) nor in `.env` (remove or comment out
the line). Afterwards, set it again and rerun the import.

## Student listings (not on the live demo)

The API can take listings from verified UMD students: post up to four photos,
edit, mark sold, delete, browse with filters, report, and delete the account. A
worker embeds each new listing from a job queue in Postgres, so it appears in
search without a restart or index rebuild. Measured on one machine with an idle
worker polling every second, posting to searchable took a median 0.80 s and at
most 1.24 s over 30 listings ([results/listing_searchable.md](results/listing_searchable.md));
a hosted worker on a schedule would be much slower.

It is off unless `LISTINGS_ENABLED=1` on Postgres. The screens for it are in the
new frontend, which is not live yet; no email is delivered and photos are stored
on local disk.
[deploy/LISTINGS.md](deploy/LISTINGS.md) covers running it, what is missing and
the known weaknesses.

## Match alerts (not on the live demo)

A verified user can save a photo search and be emailed once when a student posts
a matching item. **No email provider is chosen, so nothing is delivered**, and it
is off unless `ALERTS_ENABLED=1`. [deploy/ALERTS.md](deploy/ALERTS.md) covers
running it, why a duplicate email is still possible and what is missing.

The match threshold, 0.825 cosine similarity, was chosen on half of the held-out
products and measured on the other half
([results/alert_threshold.md](results/alert_threshold.md)):

| 1,183 matching and 1,398,306 non-matching pairs | |
|---|---|
| recall: matching pairs that would alert | 0.346 |
| non-matching pairs that would alert | 0.000085 |
| same, among products of the same type | 0.0026 |

It favours few false alerts and so misses most matches. **Amazon photos may not
represent student photos**, and none have been measured. On one machine with a
fake mailer and the worker polling every second, posting to the send call took a
median 0.67 s over 30 listings ([results/alert_delay.md](results/alert_delay.md)).

## New frontend (not live)

[`web/`](web/) is a React and TypeScript app (Vite, React Router, TanStack Query)
with API types generated from the backend's OpenAPI schema. It covers search,
accounts, listings and saved searches, except "my listings". The live site is still the plain
JavaScript one in `frontend/`. How to run and test it, and how to switch over:
[web/README.md](web/README.md).

## Running it

Python 3.11 to 3.13 (the pinned `faiss-cpu` has no build for 3.14).

```bash
python -m venv .venv && source .venv/bin/activate
pip install -r requirements.txt
echo "JWT_SECRET_KEY=$(openssl rand -hex 32)" > .env

# data pipeline, in order
cd backend/src
python scripts/download_products.py    # stream + filter the catalog into SQLite
python scripts/fetch_alt_images.py     # capture held-out eval images
python scripts/generate_embeddings.py  # CLIP-embed every product image
python scripts/build_index.py          # write products.index + id_map.npy
python scripts/generate_embeddings_siglip.py   # SigLIP, which /search serves
python scripts/build_index.py --column embedding_siglip --dim 768 \
    --index-name products_siglip.index --id-map-name id_map_siglip.npy

uvicorn main:app --reload              # serves on :8000
```

Reproducing the numbers above:

```bash
python scripts/evaluate.py       # CLIP: writes results/eval_clip.md
python scripts/evaluate.py --encoder siglip --label siglip \
    --index ../data/products_siglip.index \
    --id-map ../data/id_map_siglip.npy   # SigLIP: writes results/eval_siglip.md
python scripts/bench_latency.py  # writes results/bench_latency.md
python scripts/alert_threshold.py  # writes results/alert_threshold.md
```

## Tests

```bash
pip install -r requirements-dev.txt
ruff check .
pytest
```

The tests need no data files, model download or `.env`. They use a temporary
database, a fake encoder and a tiny FAISS index. To run them on Postgres as well,
including the pgvector search, the import and student listings, point `TEST_DATABASE_URL` at an
empty database whose name ends in `_test` (the tests drop its tables):

```bash
docker compose exec db createdb -U dormdeals dormdeals_test
TEST_DATABASE_URL=postgresql://dormdeals:$POSTGRES_PASSWORD@127.0.0.1:5432/dormdeals_test pytest
```

CI runs both on every pull request, checks that the migrations match the models
and builds the Docker image. It also type-checks and tests `web/`, checks that its
API types are current and runs one browser test against the real API with a fake
encoder.

## Stack

FastAPI, SQLAlchemy over SQLite or Postgres (pgvector, Alembic), PyTorch + HuggingFace Transformers for SigLIP
(CLIP for the offline comparison), FAISS or pgvector for vector search, vanilla JS frontend
with no build step (its React and TypeScript replacement is in `web/`).

The frontend is hosted on Vercel and the API on Azure Container Apps, where it
scales to zero when idle. See [deploy/AZURE.md](deploy/AZURE.md).

## Known limitations

- **One image per product is indexed.** A product photographed from an angle
  the catalog shot does not show is much harder to retrieve.
- **Exact-instance retrieval is a harder task than the product needs.** The
  numbers above ask whether the precise ASIN was returned; a user looking for
  "a lamp like this one" is well served by a visually similar different lamp
  that the metric scores as a miss.
- **Flat index.** Exact search is the right call at 14,873 vectors. It
  scales linearly, so a materially
  larger catalog would need an approximate index (IVF or HNSW).
- **Accounts on the live site are not durable.** SQLite lives inside the
  container, so they are lost when it restarts. Postgres support fixes this but
  has only been run locally.
- **pgvector scans every row.** There is no HNSW index, so search time grows
  with the catalog.
- **Upload limits are checked after the file arrives.** Files over 15 MB or 60
  megapixels are rejected, but the server still receives the whole upload first.
- **Very large images are slow and memory-hungry.** They are decoded one at a
  time, so a queue of them delays other searches.
- **Only direct dependencies are pinned**, so their own dependencies can change
  between builds.
- **Tests use a fake encoder and a tiny index**, so they do not check the
  real model, the real index or retrieval quality. `evaluate.py` does that, by
  hand.
- **Alerts are built but not live.** No email is delivered, and there is no
  integration with outside marketplaces.
