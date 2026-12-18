"""A small per-client request limit for /voice/*.

Every spoken turn costs speech-to-text, text-to-speech and model calls on paid or rate-limited accounts, and the
routes have no login (the demo identities are not real authentication). A sliding window per client address keeps
one visitor from using up the credit. In process memory only: nothing is stored or logged but a count.

  VOICE_RATE_LIMIT   requests per client per minute (default 90; 0 turns the limit off)
  VOICE_TRUST_PROXY  1 when running behind a proxy such as Cloud Run: the LAST X-Forwarded-For entry is the real
                     client (the proxy appends it). Otherwise the header is ignored, so it cannot be forged.
"""
import collections
import os
import time

from fastapi import HTTPException, Request

WINDOW_S = 60.0
DEFAULT_LIMIT = 90
MAX_CLIENTS = 5000
_hits: dict = collections.defaultdict(collections.deque)


def reset():
    _hits.clear()


def limit_per_minute() -> int:
    try:
        return int(os.environ.get("VOICE_RATE_LIMIT", DEFAULT_LIMIT))
    except ValueError:
        return DEFAULT_LIMIT


def client_key(request: Request) -> str:
    if os.environ.get("VOICE_TRUST_PROXY") == "1":
        xff = request.headers.get("x-forwarded-for", "")
        if xff.strip():
            return xff.split(",")[-1].strip()[:64]
    return request.client.host if request.client else "unknown"


def _trim(now: float):
    for k in [k for k, q in _hits.items() if not q or now - q[-1] > WINDOW_S]:
        del _hits[k]
    while len(_hits) > MAX_CLIENTS:   # still too many live clients: forget the oldest
        del _hits[next(iter(_hits))]


async def rate_limit(request: Request):
    if request.method == "GET" and request.url.path.rstrip("/") == "/voice":
        return   # the page itself is free
    limit = limit_per_minute()
    if limit <= 0:
        return
    now = time.monotonic()
    q = _hits[client_key(request)]
    while q and now - q[0] > WINDOW_S:
        q.popleft()
    if len(q) >= limit:
        raise HTTPException(429, "Too many voice requests. Wait a moment and try again.", headers={"Retry-After": "10"})
    q.append(now)
    if len(_hits) > MAX_CLIENTS:
        _trim(now)
