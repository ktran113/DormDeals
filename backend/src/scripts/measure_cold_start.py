"""
Times a search against a deployed backend, to measure a cold start.

Leave the service without any traffic for at least 20 minutes first, so Cloud
Run has shut the instance down, then:

    python backend/src/scripts/measure_cold_start.py https://dormdeals-....run.app

The first request is the cold one; the rest show the warm time for comparison.
Each run is appended to results/cold_start.md.
"""

import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).parent.parent.parent.parent
OUT = ROOT / "results" / "cold_start.md"
PHOTO = ROOT / "frontend" / "samples" / "chair.jpg"


def timed_search(url):
    start = time.perf_counter()
    with PHOTO.open("rb") as f:
        response = requests.post(f"{url}/search", files={"file": f}, timeout=180)
    seconds = time.perf_counter() - start
    response.raise_for_status()
    return seconds


def main():
    if len(sys.argv) != 2:
        raise SystemExit("usage: measure_cold_start.py <backend URL>")
    url = sys.argv[1].rstrip("/")
    times = [timed_search(url) for _ in range(4)]

    if not OUT.exists():
        OUT.write_text("# Cold start: seconds for one /search, from the client\n\n"
                       "| run (UTC) | first request | warm requests |\n|---|---|---|\n")
    stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M")
    warm = ", ".join(f"{t:.2f}" for t in times[1:])
    row = f"| {stamp} | {times[0]:.2f} | {warm} |\n"
    with OUT.open("a") as f:
        f.write(row)
    print(row, end="")


if __name__ == "__main__":
    main()
