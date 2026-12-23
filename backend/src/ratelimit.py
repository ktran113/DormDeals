"""
A small in-memory sliding-window rate limiter.

One process and one replica, so memory is enough (no Redis). It forgets
everything on restart, including when the app scales to zero.
"""

import os
import threading
import time

from fastapi import HTTPException


def _limit(name, default, window):
    """(hits, window in seconds). The number can be set by env var; 0 turns it off."""
    return int(os.getenv(name, default)), window


#a campus network puts many students behind one address, so the per-address
#limits are generous; the tight ones are per account
LOGIN_FAILURES = _limit("LOGIN_FAILURE_LIMIT", 50, 15 * 60)  #per client address
EMAILS_PER_ACCOUNT = _limit("EMAIL_ACCOUNT_LIMIT", 3, 60 * 60)
EMAILS_PER_ADDRESS = _limit("EMAIL_ADDRESS_LIMIT", 10, 60 * 60)  #see accounts.py
EMAILS_PER_CLIENT = _limit("EMAIL_CLIENT_LIMIT", 30, 60 * 60)
POSTS = _limit("POST_LIMIT", 20, 60 * 60)  #per account, attempts included
SAVES = _limit("SAVE_SEARCH_LIMIT", 20, 60 * 60)  #per account, attempts included
SEARCHES = _limit("SEARCH_LIMIT", 300, 60)  #per client address
QUEUE_CHECKS = _limit("QUEUE_CHECK_LIMIT", 10, 60)  #per client address

MAX_KEYS = 10_000
_hits = {}  #key -> (window, hit times)
_lock = threading.Lock()


def reset():
    with _lock:
        _hits.clear()


def take(key, limit):
    """Record a hit, or raise 429 if the key already has `limit` in the window."""
    count, window = limit
    if not count:
        return
    now = time.monotonic()
    with _lock:
        if key not in _hits and len(_hits) >= MAX_KEYS:
            _evict(now)
        times = [t for t in _hits.get(key, (window, []))[1] if now - t < window]
        if len(times) >= count:
            _hits[key] = (window, times)
            wait = max(1, int(window - (now - times[0]))) if times else window
            raise HTTPException(429, "Too many attempts. Try again later.",
                                headers={"Retry-After": str(wait)})
        _hits[key] = (window, times + [now])


def give_back(key):
    """Undo the latest hit, for limits that only count failures."""
    with _lock:
        if key in _hits and _hits[key][1]:
            _hits[key][1].pop()


def _evict(now):
    for key in [k for k, (window, times) in _hits.items()
                if not times or now - times[-1] >= window]:
        del _hits[key]
    #still full: drop the oldest keys
    while len(_hits) >= MAX_KEYS:
        del _hits[next(iter(_hits))]


def client_ip(request):
    #Azure's ingress appends the address it saw, so only the last entry counts.
    #Without a proxy in front this header can be forged.
    forwarded = request.headers.get("x-forwarded-for", "").split(",")[-1].strip()
    if forwarded:
        return forwarded
    return request.client.host if request.client else "unknown"
