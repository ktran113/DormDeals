"""
JSON logs, one object per line, with a request ID that follows a job to the worker.

What must never be logged: tokens, email addresses, photos. So:
- only the fields listed in FIELDS are added to a line
- an exception is logged as its type and stack frames, never its message, which
  can quote an address, a token or the parameters of a query
- other libraries' messages are logged without their text arguments
- uvicorn's access log is off: it writes query strings, and the unsubscribe
  token is one
"""

import contextvars
import json
import logging
import math
import re
import sys
import threading
import time
import traceback
import uuid
from collections import deque
from datetime import datetime, timezone

request_id = contextvars.ContextVar("request_id", default=None)

#our own modules, whose messages are written here to be safe
OURS = ("api", "jobs", "worker", "mailer", "__main__")
FIELDS = ("method", "route", "status", "ms", "job_id", "listing_id", "kind", "requests",
          "errors", "error_rate", "p50_ms", "p95_ms", "uptime_s", "vectors")
METHODS = ("GET", "HEAD", "POST", "PUT", "PATCH", "DELETE", "OPTIONS")

log = logging.getLogger("api")
#the name at the start of a traceback's last line, without the message after it
ERROR_NAME = re.compile(r"((?:\w+\.)*\w*(?:Error|Exception|Exit|Interrupt|Timeout))(?::|$)")
KEPT = 1000  #how many recent requests the percentiles are taken over


class Requests:
    """Figures for this process. They start again whenever it does, including after
    the app has scaled to zero."""

    def __init__(self):
        self.lock = threading.Lock()
        self.reset()

    def reset(self):
        with self.lock:
            self.started = time.monotonic()
            self.total = 0
            self.errors = 0
            self.recent = deque(maxlen=KEPT)

    def record(self, status, ms):
        with self.lock:
            self.total += 1
            self.errors += status >= 500
            self.recent.append(ms)

    def summary(self):
        with self.lock:
            times = sorted(self.recent)
            total, errors = self.total, self.errors

        def percentile(p):
            #nearest rank: a time that really was measured
            return round(times[math.ceil(p * len(times)) - 1], 1) if times else None

        return {"requests": total, "errors": errors,
                "error_rate": round(errors / total, 4) if total else 0.0,
                "p50_ms": percentile(0.5), "p95_ms": percentile(0.95),
                "uptime_s": int(time.monotonic() - self.started)}


requests = Requests()  #this process's own


def new_request_id():
    return uuid.uuid4().hex


def frames(tb):
    """Where it happened, without the source lines or any values."""
    return [f"{f.filename}:{f.lineno} in {f.name}" for f in traceback.extract_tb(tb)]


def describe(error):
    """An exception as text that is safe to keep: its type and where it was raised."""
    where = frames(error.__traceback__)
    return type(error).__name__ + (f" at {where[-1]}" if where else "")


def _chain(error):
    seen = []
    while error is not None and error not in seen:
        seen.append(error)
        error = error.__cause__ or (None if error.__suppress_context__ else error.__context__)
    return seen


def _message(record):
    if record.name in OURS:
        return record.getMessage()
    if not isinstance(record.msg, str):
        return type(record.msg).__name__
    #uvicorn reports a failed startup as a ready-made traceback, message included
    if "Traceback (most recent call last)" in record.msg:
        lines = record.msg.splitlines()
        where = [line.strip() for line in lines if line.startswith('  File "')]
        return "\n".join(where + [m[1] for m in map(ERROR_NAME.match, lines) if m])
    #uvicorn's own bind address, the one line with text worth filling in
    if record.name == "uvicorn.error" and record.msg.startswith("Uvicorn running on "):
        return record.getMessage()
    #numbers are safe to fill in; text may be a URL, a query or an address
    if isinstance(record.args, tuple) and all(isinstance(a, (int, float)) for a in record.args):
        return record.getMessage()
    return record.msg


class JsonFormatter(logging.Formatter):
    def format(self, record):
        line = {"time": datetime.fromtimestamp(record.created, timezone.utc).isoformat(),
                "level": record.levelname, "logger": record.name, "message": _message(record)}
        if request_id.get():
            line["request_id"] = request_id.get()
        line.update({name: getattr(record, name) for name in FIELDS if hasattr(record, name)})
        if record.exc_info and record.exc_info[1] is not None:
            chain = _chain(record.exc_info[1])
            line["error"] = [type(e).__name__ for e in chain]
            line["stack"] = frames(chain[0].__traceback__)
        return json.dumps(line)


class Handler(logging.StreamHandler):
    #looked up each time, so that whatever replaces stderr is written to
    @property
    def stream(self):
        return sys.stderr

    @stream.setter
    def stream(self, value):
        pass


_handler = Handler()
_handler.setFormatter(JsonFormatter())


def _uncaught(kind, error, tb):
    logging.getLogger("api").critical("uncaught exception", exc_info=(kind, error, tb))


def setup():
    """Send all logging through the formatter above. Safe to call again.

    The API calls it on import and again at startup, because uvicorn may
    configure its own logging in between.
    """
    root = logging.getLogger()
    if _handler not in root.handlers:
        root.addHandler(_handler)
    root.setLevel(logging.INFO)
    for name in ("uvicorn", "uvicorn.error"):
        logger = logging.getLogger(name)
        logger.handlers.clear()
        logger.propagate = True
    access = logging.getLogger("uvicorn.access")
    access.handlers.clear()
    access.propagate = False
    access.disabled = True
    sys.excepthook = _uncaught


class RequestLog:
    """One line for each request, and every so often a summary of them.

    The route is logged as its template ("/listings/{listing_id}"), never the
    path or query that was asked for. The ID is made here; one sent by the
    client is ignored.
    """

    def __init__(self, app, summary_every=300):
        self.app = app
        self.summary_every = summary_every
        self.last_summary = time.monotonic()
        self.lock = threading.Lock()

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        rid = new_request_id()
        token = request_id.set(rid)
        status = 500  #what the server answers if the app raises before starting
        started = False
        start = time.perf_counter()

        async def send_with_id(message):
            nonlocal status, started
            if message["type"] == "http.response.start":
                status = message["status"]
                started = True
                message["headers"] = [*message.get("headers", []),
                                      (b"x-request-id", rid.encode())]
            await send(message)

        try:
            await self.app(scope, receive, send_with_id)
        except Exception:
            status = 500
            log.exception("unhandled error")
            #answered here so that the reply carries the ID; the error still propagates
            if not started:
                await send_with_id({"type": "http.response.start", "status": 500,
                                    "headers": [(b"content-type", b"text/plain; charset=utf-8")]})
                await send({"type": "http.response.body", "body": b"Internal Server Error"})
            raise
        finally:
            self.finish(scope, status, (time.perf_counter() - start) * 1000)
            request_id.reset(token)

    def finish(self, scope, status, ms):
        #set by the router when a route matched; static files and 404s have none
        route = getattr(scope.get("route"), "path", None) or "other"
        method = scope["method"] if scope["method"] in METHODS else "other"
        log.info("request", extra={"method": method, "route": route, "status": status,
                                   "ms": round(ms, 1)})
        #health checks would swamp the latency figures
        if not route.startswith("/health"):
            requests.record(status, ms)
        with self.lock:
            due = time.monotonic() - self.last_summary >= self.summary_every
            if due:
                self.last_summary = time.monotonic()
        if due:
            log_summary()


def log_summary():
    log.info("request summary", extra=requests.summary())
