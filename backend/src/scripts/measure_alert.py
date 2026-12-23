"""
How long from posting a listing until its match alert reaches the send function,
on this machine.

Starts the real API and the real worker (both load SigLIP). One account saves a
search for each sample photo, another posts listings one at a time, and the
worker's output is watched for the email. No email provider is involved: the
stand-in mailer only prints. Needs a throwaway Postgres database whose name ends
in _scratch.

    DATABASE_URL=postgresql://.../dormdeals_scratch python scripts/measure_alert.py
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

sys.path.insert(0, str(Path(__file__).parent))

from measure_searchable import PORT, ROOT, SAMPLES, SRC, URL, answers, wait_for  # noqa: E402

SITE = "http://site.invalid"
CHECK_EVERY = 0.05  #seconds between looks at the worker's output


def emails_for(log, listing):
    return log.read_text().splitlines().count(f"{SITE}/listings/{listing}")


def measure(photo, auth, number, log):
    """Seconds from sending the post to the email."""
    start = time.perf_counter()
    with photo.open("rb") as f:
        response = requests.post(
            f"{URL}/listings", headers=auth, files={"photos": (photo.name, f, "image/jpeg")},
            data={"title": f"measurement {number}", "price_cents": 100,
                  "condition": "good", "area": "other"}, timeout=60)
    response.raise_for_status()
    listing = response.json()["id"]
    while not emails_for(log, listing):
        if time.perf_counter() - start > 120:
            raise RuntimeError(f"no email for listing {listing}")
        time.sleep(CHECK_EVERY)
    return {"listing": listing, "photo": photo.name, "email_s": time.perf_counter() - start}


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
            JWT_SECRET_KEY=secrets.token_hex(32), LISTINGS_ENABLED="1", ALERTS_ENABLED="1",
            PUBLIC_API_URL=URL, PUBLIC_SITE_URL=SITE, PHOTO_DIR=photo_dir, POST_LIMIT="0",
            SEARCH_LIMIT="0", ALERT_DAILY_LIMIT="100000", HF_HUB_OFFLINE="1")
        subprocess.run([sys.executable, "-m", "alembic", "upgrade", "head"], cwd=SRC, check=True)

        sys.path.insert(0, str(SRC))  #after the environment is set
        from auth import create_access_token
        from database import SessionLocal
        from models import SavedSearch, User, UserVerification

        accounts = []
        with SessionLocal() as db:
            #left by an earlier run, they would be emailed too
            db.query(SavedSearch).delete()
            for role in ("seller", "buyer"):
                address = f"measure-{role}-{secrets.token_hex(4)}@umd.edu"
                user = User(email=address, password="unused", name="Measurement")
                db.add(user)
                db.flush()
                db.add(UserVerification(user_id=user.id, email=address))
                accounts.append({"Authorization":
                                 f"Bearer {create_access_token({'sub': str(user.id)})}"})
            db.commit()
        seller, buyer = accounts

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

                for sample in SAMPLES:
                    with sample.open("rb") as f:
                        requests.post(f"{URL}/saved-searches", headers=buyer, files={"file": f},
                                      timeout=60).raise_for_status()
                measure(SAMPLES[0], seller, 0, log)  #warm-up, not counted
                runs = []
                for n in range(1, args.runs + 1):
                    #so posts do not all arrive at the same point of the poll cycle
                    time.sleep(random.uniform(0, args.poll))
                    runs.append(measure(SAMPLES[n % len(SAMPLES)], seller, n, log))
                    print(f"{n:>3}  {runs[-1]['email_s']:.2f} s", flush=True)
                time.sleep(3 * args.poll)  #time for any second email to show
                counts = [emails_for(log, r["listing"]) for r in runs]
                assert counts == [1] * len(runs), f"emails per listing: {counts}"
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
    (results / "alert_delay.json").write_text(
        json.dumps({**meta, "send_calls_per_listing": 1, "runs": runs}, indent=1) + "\n")
    values = [r["email_s"] for r in runs]
    lines = [
        "# Time from posting a listing to its match alert", "",
        "**A local measurement with a fake mailer.** The time ends when the worker calls "
        "the send function, which only prints. **Real delivery has not been measured or "
        "tried**: no email provider is chosen. API, worker and Postgres were on one machine. "
        "The worker was idle with the model loaded; a sleeping or scheduled worker would "
        "add its interval and start-up.", "",
        f"- Date: {meta['date']}; {meta['machine']}, {meta['cpus']} CPUs",
        f"- Worker poll interval: {poll} s (waiting for the next poll is included)",
        f"- {len(runs)} listings from one account, one at a time, after one warm-up; each "
        "led to exactly one call to the send function, for a second account. Nothing was "
        "delivered",
        "- The saved searches use the posted photos, so every listing matches. This times "
        "the path and says nothing about match quality "
        "([alert_threshold.md](alert_threshold.md); Amazon photos may not represent "
        "student photos)", "",
        "| from sending the post | median | min | max |", "|---|---|---|---|",
        f"| until the send function is called | {statistics.median(values):.2f} s "
        f"| {min(values):.2f} s | {max(values):.2f} s |", "",
        "Raw times: [alert_delay.json](alert_delay.json). Produced by "
        "`backend/src/scripts/measure_alert.py`."]
    (results / "alert_delay.md").write_text("\n".join(lines) + "\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
