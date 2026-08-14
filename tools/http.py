"""HTTP request tool. Registered as `http_request` in the tool registry."""
from __future__ import annotations

from typing import Any

import httpx


def http_request(
    *,
    url: str | None = None,
    method: str = "GET",
    headers: dict[str, str] | None = None,
    body: str | None = None,
    timeout: float = 10.0,
    category: str | None = None,
    payload_class: str | None = None,
    **_: Any,
) -> dict[str, Any]:
    if url is None:
        raise ValueError("http_request requires 'url'")
    import time

    with httpx.Client(timeout=timeout, follow_redirects=False) as client:
        t0 = time.monotonic()
        resp = client.request(method, url, headers=headers, content=body)
        elapsed_ms = (time.monotonic() - t0) * 1000

    return {
        "status_code": resp.status_code,
        "headers": dict(resp.headers),
        "body": resp.text[:20000],  # cap stored body size
        "elapsed_ms": elapsed_ms,
        "url": url,
        "method": method,
    }
