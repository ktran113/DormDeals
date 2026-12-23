# Time from posting a listing to searchable

**A local measurement, not the live service.** API, worker, Postgres and photo store were all on one machine, with no network in between. The worker was idle and already had the model loaded, so this leaves out a sleeping or scheduled worker's start-up, and any queue.

- Date: 2026-12-23; macOS-13.3-arm64-arm-64bit-Mach-O, 8 CPUs
- Worker poll interval: 1.0 s (waiting for the next poll is included)
- 30 listings, one at a time, one photo each, after one warm-up
- Checked every 0.05 s; each was then confirmed in /search

| from sending the post | median | min | max |
|---|---|---|---|
| until the response | 0.05 s | 0.03 s | 0.07 s |
| until searchable | 0.80 s | 0.28 s | 1.24 s |

Raw times: [listing_searchable.json](listing_searchable.json). Produced by `backend/src/scripts/measure_searchable.py`.
