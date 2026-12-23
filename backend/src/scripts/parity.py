"""
Compares pgvector with FAISS on the same queries, vectors and machine.

Needs the SQLite database, the FAISS index, the image cache, a saved evaluation
run (backend/data/eval_siglip.json) and an imported Postgres (import_sqlite.py).
Run from backend/src/:

    PARITY_DATABASE_URL=postgresql://... python scripts/parity.py

The queries are exactly the ones in the saved run; nothing is resampled. Their
embeddings are computed once, from cached images only, and saved to
backend/data/. Nothing else in backend/data/ is written.

Writes results/pgvector_vs_faiss.md, with the raw numbers next to it.
"""

import argparse
import json
import os
import platform
import shutil
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import faiss
import numpy as np
from PIL import Image
from sqlalchemy import create_engine, text
from sqlalchemy.orm import sessionmaker

sys.path.insert(0, str(Path(__file__).parent.parent))  #allow flat imports from src/
sys.path.insert(0, str(Path(__file__).parent))

from bench_latency import bench_build, query_image  # noqa: E402
from imgcache import _path as cache_path  # noqa: E402
from metrics import metrics  # noqa: E402
from search import FaissSearcher, PgvectorSearcher  # noqa: E402

DATA_DIR = Path(__file__).parent.parent.parent / "data"
RESULTS_DIR = Path(__file__).parent.parent.parent.parent / "results"
QUERIES = DATA_DIR / "eval_query_embeddings_siglip.npz"
K = 10
#scores closer than this are the same score computed two ways in float32
TIE = 1e-6


def load_queries(records):
    """(n, 768) query vectors in the order of the saved run, created once."""
    urls = [r["url"] for r in records]
    if QUERIES.exists():
        saved = np.load(QUERIES)
        if saved["urls"].tolist() != urls:
            raise SystemExit(f"{QUERIES.name} holds different queries from the saved run")
        return saved["vectors"]

    missing = [u for u in urls if not cache_path(u).exists()]
    if missing:
        raise SystemExit(f"{len(missing)} query images are not cached, starting with {missing[0]}")

    from embeddings_siglip import gen_embeddings
    vectors = []
    for start in range(0, len(urls), 48):
        images = [Image.open(cache_path(u)).convert("RGB") for u in urls[start:start + 48]]
        vectors.append(np.atleast_2d(gen_embeddings(images)))
        print(f"  embedded {start + len(images)}/{len(urls)}", flush=True)
    vectors = np.concatenate(vectors).astype(np.float32)
    with open(QUERIES, "xb") as f:  #never overwrite
        np.savez(f, vectors=vectors, urls=np.array(urls),
                 product_ids=np.array([r["product_id"] for r in records]))
    return vectors


def run(searcher, vectors):
    results, times = [], []
    for vector in vectors:
        start = time.perf_counter()
        results.append(searcher.search(vector, K))
        times.append((time.perf_counter() - start) * 1000)
    return results, times


def score(records, results):
    rows = []
    for record, result in zip(records, results):
        hits = [pid for pid, _ in result]
        pid = record["product_id"]
        rows.append({"rank": hits.index(pid) + 1 if pid in hits else None})
    return metrics(rows, K)


def compare(a, b):
    """How one query's two top-k lists differ: identical, tie or different."""
    ids_a, ids_b = [p for p, _ in a], [p for p, _ in b]
    if ids_a == ids_b:
        return "identical"
    #a tie: the scores agree place by place, so only equally scored items moved
    if len(a) == len(b) and all(abs(x - y) <= TIE for (_, x), (_, y) in zip(a, b)):
        return "tie"
    return "different"


def server_latency(url, levels, n_requests):
    """The HTTP benchmark, once per backend. FAISS serves a copy of the SQLite file."""
    blob = query_image()
    out = {}
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "dorm_deals.db"
        shutil.copyfile(DATA_DIR / "dorm_deals.db", copy)
        for name, database, port in [("faiss", f"sqlite:///{copy}", 8801),
                                     ("pgvector", url, 8802)]:
            out[name] = bench_build(name, "main:app", port, blob, levels, n_requests, 5,
                                    env={"DATABASE_URL": database})
    return out


def report(out, toast=None):
    """toast: the same measurement before the vectors were stored inline."""
    f, p = out["metrics"]["faiss"], out["metrics"]["pgvector"]
    agree = out["agreement"]
    lines = [
        "# pgvector vs FAISS", "",
        f"Measured {out['date']} by `backend/src/scripts/parity.py`; raw numbers in "
        "`pgvector_vs_faiss.json`.", "",
        f"{out['machine']}. {out['postgres']}, running in Docker's Linux VM on the same "
        "machine, while FAISS and the API run directly on macOS. The pgvector figures "
        "therefore include the cost of crossing into the VM. The VM has "
        #the fallback is the recorded run, made before the size was saved
        f"{out.get('vm', '4 CPUs and 3.8 GB of memory')}.", "",
        f"Both search the same {out['vectors']:,} SigLIP vectors exactly (no HNSW or "
        f"other index), with the same {f['n']:,} saved query embeddings. The vector column "
        f"is stored {out['storage']}.", "",
        "## Top-10 agreement", "",
        "| result | queries |", "|---|---|",
        f"| same products in the same order | {agree['identical']:,} |",
        f"| differ only among equal scores (within {TIE:g}) | {agree['tie']:,} |",
        f"| differ otherwise | {agree['different']:,} |", "",
        "## Retrieval quality", "",
        "| metric | FAISS | pgvector |", "|---|---|---|",
    ]
    for key in ("recall@1", "recall@5", "recall@10", "MRR"):
        lines.append(f"| {key} | {f[key]:.3f} | {p[key]:.3f} |")
    lines += ["", "## Vector search alone", "",
              "One query at a time, from Python, no model and no HTTP.", "",
              "| backend | p50 (ms) | p95 (ms) |", "|---|---|---|"]
    for name, label in (("faiss", "FAISS"), ("pgvector", "pgvector")):
        t = out["search_only_ms"][name]
        lines.append(f"| {label} | {t['p50']:.1f} | {t['p95']:.1f} |")
    lines += ["", "## `/search` end to end", "",
              f"{out['requests']} requests per level after warmup, one server at a time, "
              "the same image each time (the method of `bench_latency.md`).", "",
              "| concurrency | backend | p50 (ms) | p95 (ms) | req/s | failed |",
              "|---|---|---|---|---|---|"]
    for c in out["levels"]:
        for name, label in (("faiss", "FAISS"), ("pgvector", "pgvector")):
            r = out["server"][name][str(c)]
            lines.append(f"| {c} | {label} | {r['p50']:.0f} | {r['p95']:.0f} | "
                         f"{r['throughput_rps']:.1f} | {r['failed']} |")
    if toast:
        lines += ["", "## Storing the vectors inline", "",
                  "The first run left the column at Postgres's default, which moves values "
                  "this large out of the table (TOAST), so each scan fetched every vector "
                  "separately. Raw numbers in `pgvector_vs_faiss_toast.json`.", "",
                  "| pgvector | default storage | inline |", "|---|---|---|"]
        for key, label in (("p50", "vector search alone, p50 (ms)"),
                           ("p95", "vector search alone, p95 (ms)")):
            lines.append(f"| {label} | {toast['search_only_ms']['pgvector'][key]:.1f} | "
                         f"{out['search_only_ms']['pgvector'][key]:.1f} |")
        for c in out["levels"]:
            a, b = toast["server"]["pgvector"][str(c)], out["server"]["pgvector"][str(c)]
            lines.append(f"| `/search` p95 at {c} (ms) | {a['p95']:.0f} | {b['p95']:.0f} |")
    lines += [
        "", "## Reading this", "",
        "pgvector is slower than FAISS. Most of `/search` is the model, so the gap is "
        "much smaller end to end than for the vector search alone. In exchange a product "
        "is searchable as soon as its row is committed, there is no index file to rebuild "
        "or ship, and products, vectors and accounts are in one database. The scan is "
        "still linear, so it grows with the catalog.", "",
        "Recall can differ in the third decimal although no score differs: products with "
        "identical images tie, and the two backends order them differently.", "",
        "Each figure is from a single run on a laptop with other programs open, so "
        "small differences between rows may be noise. Postgres was on the same machine: "
        "the network time to a managed database is not measured.",
    ]
    return "\n".join(lines) + "\n"


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--requests", type=int, default=250)
    ap.add_argument("--concurrency", type=int, nargs="+", default=[1, 4, 8, 16])
    args = ap.parse_args()
    url = os.environ.get("PARITY_DATABASE_URL")
    if not url:
        raise SystemExit("Set PARITY_DATABASE_URL to the imported postgresql:// database.")
    url = url.replace("postgresql://", "postgresql+psycopg://", 1)

    saved = json.loads((DATA_DIR / "eval_siglip.json").read_text())
    records = saved["records"]
    vectors = load_queries(records)

    searcher = FaissSearcher(faiss.read_index(str(DATA_DIR / "products_siglip.index")),
                             np.load(DATA_DIR / "id_map_siglip.npy"))
    faiss_results, faiss_times = run(searcher, vectors)
    got = score(records, faiss_results)
    want = metrics(records, K)
    #the saved vectors must reproduce the published numbers before comparing
    for key, value in want.items():
        if round(got[key], 3) != round(value, 3):
            raise SystemExit(f"FAISS on the saved queries gives {key} {got[key]:.3f}, "
                             f"the saved run {value:.3f}")
    print("FAISS reproduces the saved run:", {k: round(v, 3) for k, v in got.items()})

    engine = create_engine(url)
    with engine.connect() as conn:
        postgres = "PostgreSQL " + conn.scalar(text("SHOW server_version")).split()[0]
        postgres += " with pgvector " + conn.scalar(text(
            "SELECT extversion FROM pg_extension WHERE extname = 'vector'"))
    pg = PgvectorSearcher(sessionmaker(bind=engine))
    if pg.count() != searcher.count():
        raise SystemExit(f"Postgres has {pg.count()} vectors, FAISS {searcher.count()}")
    pg_results, pg_times = run(pg, vectors)
    with engine.connect() as conn:
        inline = conn.scalar(text(
            "SELECT attstorage = 'p' FROM pg_attribute WHERE attname = 'embedding_siglip' "
            "AND attrelid = 'products'::regclass"))

    kinds = [compare(a, b) for a, b in zip(faiss_results, pg_results)]
    queries = [{"url": r["url"], "product_id": r["product_id"], "result": kind,
                "faiss": a, "pgvector": b}
               for r, kind, a, b in zip(records, kinds, faiss_results, pg_results)
               if kind != "identical"]

    def percentiles(times):
        cuts = statistics.quantiles(times, n=100)
        return {"p50": cuts[49], "p95": cuts[94]}

    server = server_latency(url, args.concurrency, args.requests)
    cpus, memory = subprocess.run(["docker", "info", "--format", "{{.NCPU}} {{.MemTotal}}"],
                                  capture_output=True, text=True, check=True).stdout.split()
    chip = subprocess.run(["sysctl", "-n", "machdep.cpu.brand_string"],
                          capture_output=True, text=True).stdout.strip()
    out = {
        "date": date.today().isoformat(),
        "machine": f"{chip or platform.machine()}, macOS {platform.mac_ver()[0]}",
        "postgres": postgres,
        "vm": f"{cpus} CPUs and {int(memory) / 2**30:.1f} GB of memory",
        "storage": "inline (STORAGE PLAIN)" if inline else "with Postgres's default (TOAST)",
        "vectors": searcher.count(),
        "requests": args.requests,
        "levels": args.concurrency,
        "metrics": {"faiss": got, "pgvector": score(records, pg_results)},
        "agreement": {k: kinds.count(k) for k in ("identical", "tie", "different")},
        "search_only_ms": {"faiss": percentiles(faiss_times), "pgvector": percentiles(pg_times)},
        "server": {name: {str(c): v for c, v in grid.items()} for name, grid in server.items()},
        "queries_that_differ": queries,
    }
    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / "pgvector_vs_faiss.json").write_text(json.dumps(out, indent=1) + "\n")
    before = RESULTS_DIR / "pgvector_vs_faiss_toast.json"
    summary = report(out, json.loads(before.read_text()) if before.exists() else None)
    (RESULTS_DIR / "pgvector_vs_faiss.md").write_text(summary)
    print("\n" + summary)


if __name__ == "__main__":
    main()
