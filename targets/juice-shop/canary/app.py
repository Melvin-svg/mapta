"""Minimal out-of-band callback catcher used as the SSRF / blind-injection
validation oracle (reviewed plan §25.2 Gap 2).

Any request made against this service is proof that a target-controlled
process reached out to a host it should not have been able to reach. Callers
register a token before issuing a test, then poll for hits against that
token.
"""
from collections import defaultdict
from datetime import datetime, timezone
from threading import Lock

from fastapi import FastAPI, Request

app = FastAPI(title="mapta-lab canary")

_hits: dict[str, list[dict]] = defaultdict(list)
_lock = Lock()


@app.api_route("/hit/{token}", methods=["GET", "POST", "PUT", "DELETE"])
async def record_hit(token: str, request: Request):
    body = await request.body()
    record = {
        "timestamp": datetime.now(timezone.utc).isoformat(),
        "method": request.method,
        "headers": dict(request.headers),
        "remote_addr": request.client.host if request.client else None,
        "body_len": len(body),
    }
    with _lock:
        _hits[token].append(record)
    return {"status": "recorded"}


@app.get("/check/{token}")
async def check_hits(token: str):
    with _lock:
        hits = list(_hits.get(token, []))
    return {"token": token, "hit_count": len(hits), "hits": hits}


@app.delete("/check/{token}")
async def clear_hits(token: str):
    with _lock:
        _hits.pop(token, None)
    return {"status": "cleared"}
