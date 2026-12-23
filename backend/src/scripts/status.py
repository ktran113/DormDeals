"""
Is it healthy, and who is using it?

    python scripts/status.py --url https://the-api     #from backend/src/

Checks /health at --url (or BACKEND_URL). With a Postgres DATABASE_URL it also
reads the job queue and usage counts straight from the database, so set
TEST_ACCOUNT_EMAILS here as on the server. Exits 1 if something is wrong, and 2
if there was nothing it could check.
"""

import argparse
import os
import sys
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from database import IS_POSTGRES  # noqa: E402


def check_health(url):
    try:
        #long enough for an app that has to wake up
        response = requests.get(f"{url.rstrip('/')}/health", timeout=120)
        response.raise_for_status()
        health = response.json()
    except (requests.RequestException, ValueError) as error:
        print(f"API: DOWN ({type(error).__name__})")
        return False
    ok = health.get("status") == "ok" and health.get("indexed", 0) > 0
    print(f"API: {'up' if ok else 'BROKEN'}, {health.get('indexed')} items indexed, "
          f"listings {'on' if health.get('listings') else 'off'}")
    return ok


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", default=os.getenv("BACKEND_URL", ""))
    args = parser.parse_args()

    ok = True
    if args.url:
        ok = check_health(args.url)
    else:
        print("API: not checked, give --url")

    if not IS_POSTGRES:
        #not connected to: that would be the file in backend/data/
        print("Database: not Postgres, so there are no queue or usage counts")
        if not args.url:
            print("Nothing was checked.")
            return 2
        return 0 if ok else 1

    import stats  #noqa: E402

    queue = stats.queue()
    found = stats.problems(queue)
    print(f"Queue: {', '.join(found).upper() if found else 'ok'}")
    for title, figures in (("Queue", queue), ("Usage", stats.usage())):
        print(f"\n{title}")
        for name, value in figures.items():
            print(f"  {name:<18}{value}")
    return 0 if ok and not found else 1


if __name__ == "__main__":
    sys.exit(main())
