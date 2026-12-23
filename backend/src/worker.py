"""
Embeds new listings, so that they appear in search, and sends match alerts.

Run from backend/src/, with the same DATABASE_URL, PHOTO_DIR and alert settings as the API.
With alerts on it also needs the API's JWT_SECRET_KEY, to sign unsubscribe links:

    python worker.py            #keeps polling, for an always-on worker
    python worker.py --drain    #empties the queue and exits, for a scheduled job
"""

import argparse
import logging
import time

import alerts
import jobs
import photos
from database import IS_POSTGRES
from embeddings_siglip import gen_embeddings, load_model

log = logging.getLogger("worker")


def run(encode, store, drain=False, poll=1.0):
    while True:
        try:
            if jobs.run_once(encode, store):
                continue
        except Exception:
            #usually the database being away; a scheduled run reports it instead
            if drain:
                raise
            log.exception("could not reach the queue")
        if drain:
            return
        time.sleep(poll)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--drain", action="store_true", help="exit when no job is due")
    parser.add_argument("--poll", type=float, default=1.0, help="seconds between checks")
    args = parser.parse_args()

    if not IS_POSTGRES:
        raise SystemExit("The worker needs a Postgres DATABASE_URL.")
    alerts.check_settings()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(message)s")
    #a polling worker loads now; a drain run loads only if there is a job, so
    #that a scheduled run with an empty queue stays short
    if not args.drain:
        load_model()
    log.info("ready")
    run(gen_embeddings, photos.get_photo_store(), drain=args.drain, poll=args.poll)


if __name__ == "__main__":
    main()
