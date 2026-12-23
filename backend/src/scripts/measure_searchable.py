"""
How long from posting a listing until it is searchable, on this machine.

Starts the real API and the real worker (both load SigLIP), posts listings one
at a time and watches for each to turn searchable. Needs a throwaway Postgres
database whose name ends in _scratch; it is migrated here and left with the data.

    DATABASE_URL=postgresql://.../dormdeals_scratch python scripts/measure_searchable.py
"""

import argparse
import json
import os
import platform
import random
import secrets
import statistics
import subprocess
import sys
import tempfile
import time
from datetime import date
from pathlib import Path

import requests

SRC = Path(__file__).resolve().parent.parent
ROOT = SRC.parent.parent
SAMPLES = sorted((ROOT / "frontend" / "samples").glob("*.jpg"))
PORT = 8811
URL = f"http://127.0.0.1:{PORT}"
CHECK_EVERY = 0.05  #seconds between looks at the listing


def wait_for(ready, process, seconds, what):
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError(f"{what} exited with {process.returncode}")
        if ready():
            return
        time.sleep(0.5)
    raise RuntimeError(f"{what} was not ready in {seconds} s")


def answers():
    try:
        return requests.get(f"{URL}/health", timeout=2).ok
    except requests.RequestException:
        return False


def measure(photo, auth, number):
    """Seconds from sending the post to the response, and to searchable."""
    start = time.perf_counter()
    with photo.open("rb") as f:
        response = requests.post(
            f"{URL}/listings", headers=auth, files={"photos": (photo.name, f, "image/jpeg")},
            data={"title": f"measurement {number}", "price_cents": 100,
                  "condition": "good", "area": "other"}, timeout=60)
    response.raise_for_status()
    posted = time.perf_counter() - start
    listing = response.json()["id"]
    while True:
        state = requests.get(f"{URL}/listings/{listing}", headers=auth,
                             timeout=30).json()["search_state"]
        searchable = time.perf_counter() - start
        if state == "searchable":
            break
        if state == "failed" or searchable > 120:
            raise RuntimeError(f"listing {listing} is {state} after {searchable:.0f} s")
        time.sleep(CHECK_EVERY)
    #check it against search itself, outside the timing
    with photo.open("rb") as f:
        found = requests.post(f"{URL}/search", params={"grouped": True, "k": 50},
                              files={"file": f}, timeout=60).json()
    assert listing in [x["id"] for x in found["listings"]], f"listing {listing} not in search"
    return {"photo": photo.name, "posted_s": posted, "searchable_s": searchable}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runs", type=int, default=30)
    parser.add_argument("--poll", type=float, default=1.0, help="the worker's poll interval")
    args = parser.parse_args()

    url = os.getenv("DATABASE_URL", "")
    if not (url.startswith("postgres") and url.split("?")[0].endswith("_scratch")):
        raise SystemExit("Set DATABASE_URL to a Postgres database whose name ends in _scratch.")

    with tempfile.TemporaryDirectory() as photo_dir:
        os.environ.update(
            JWT_SECRET_KEY=secrets.token_hex(32), LISTINGS_ENABLED="1", PHOTO_DIR=photo_dir,
            POST_LIMIT="0", SEARCH_LIMIT="0", HF_HUB_OFFLINE="1")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=SRC, check=True)

        sys.path.insert(0, str(SRC))  #after the environment is set
        from auth import create_access_token
        from database import SessionLocal
        from models import User, UserVerification

        with SessionLocal() as db:
            address = f"measure-{secrets.token_hex(4)}@umd.edu"
            user = User(email=address, password="unused", name="Measurement")
            db.add(user)
            db.flush()
            db.add(UserVerification(user_id=user.id, email=address))
            db.commit()
            auth = {"Authorization": f"Bearer {create_access_token({'sub': str(user.id)})}"}

        log = Path(photo_dir) / "worker.log"
        processes = []
        try:
            with log.open("w") as out:
                processes.append(subprocess.Popen(
                    [sys.executable, "-m", "uvicorn", "main:app", "--port", str(PORT),
                     "--log-level", "warning"], cwd=SRC, stdout=subprocess.DEVNULL))
                processes.append(subprocess.Popen(
                    [sys.executable, "worker.py", "--poll", str(args.poll)], cwd=SRC,
                    stdout=out, stderr=out))
                wait_for(answers, processes[0], 300, "the API")
                wait_for(lambda: "ready" in log.read_text(), processes[1], 300, "the worker")

                measure(SAMPLES[0], auth, 0)  #warm-up, not counted
                runs = []
                for n in range(1, args.runs + 1):
                    #so posts do not all arrive at the same point of the poll cycle
                    time.sleep(random.uniform(0, args.poll))
                    runs.append(measure(SAMPLES[n % len(SAMPLES)], auth, n))
                    print(f"{n:>3}  {runs[-1]['searchable_s']:.2f} s", flush=True)
        finally:
            for process in processes:
                process.terminate()
            for process in processes:
                try:
                    process.wait(timeout=30)
                except subprocess.TimeoutExpired:
                    process.kill()

    report(runs, args.poll)


def report(runs, poll):
    meta = {"date": date.today().isoformat(), "machine": platform.platform(),
            "cpus": os.cpu_count(), "worker_poll_s": poll, "check_every_s": CHECK_EVERY}
    results = ROOT / "results"
    (results / "listing_searchable.json").write_text(
        json.dumps({**meta, "runs": runs}, indent=1) + "\n")

    lines = ["# Time from posting a listing to searchable", "",
             "**A local measurement, not the live service.** API, worker, Postgres and photo "
             "store were all on one machine, with no network in between. The worker was idle "
             "and already had the model loaded, so this leaves out a sleeping or "
             "scheduled worker's start-up, and any queue.", "",
             f"- Date: {meta['date']}; {meta['machine']}, {meta['cpus']} CPUs",
             f"- Worker poll interval: {poll} s (waiting for the next poll is included)",
             f"- {len(runs)} listings, one at a time, one photo each, after one warm-up",
             f"- Checked every {CHECK_EVERY} s; each was then confirmed in /search", "",
             "| from sending the post | median | min | max |", "|---|---|---|---|"]
    for label, key in (("until the response", "posted_s"), ("until searchable", "searchable_s")):
        values = [r[key] for r in runs]
        lines.append(f"| {label} | {statistics.median(values):.2f} s | {min(values):.2f} s "
                     f"| {max(values):.2f} s |")
    lines += ["", "Raw times: [listing_searchable.json](listing_searchable.json). Produced by "
                  "`backend/src/scripts/measure_searchable.py`."]
    (results / "listing_searchable.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
