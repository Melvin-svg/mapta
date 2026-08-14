"""Per-tool-call policy enforcement (reviewed plan §25.2 Gap 1).

The tool registry restricts *which* tools the Coordinator can call; this
module is what happens *inside* a call once invoked. Every check here runs
on every individual tool call — the allowlist is deliberately not cached at
job start, so a manifest change or expired job takes effect immediately.
"""
from __future__ import annotations

import os
import time
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import urlparse

import yaml


class PolicyViolation(Exception):
    """Raised when a tool call is rejected by the policy layer."""


@dataclass
class TargetManifest:
    target_id: str
    allowed_hosts: set[str]
    canary_allowed_hosts: set[str]
    categories: set[str]
    sensitive_markers: list[str]
    payload_classes: dict[str, set[str]]
    requests_per_second: float
    burst: int

    @classmethod
    def load(cls, path: str | Path) -> "TargetManifest":
        raw = Path(path).read_text()
        # Resolve ${VAR} references against the environment (base_url etc. are
        # informational here; only host allowlists are enforced).
        for key, value in os.environ.items():
            raw = raw.replace(f"${{{key}}}", value)
        data = yaml.safe_load(raw)
        return cls(
            target_id=data["target_id"],
            allowed_hosts=set(data.get("allowed_hosts", [])),
            canary_allowed_hosts=set(data.get("canary", {}).get("allowed_hosts", [])),
            categories=set(data.get("categories", [])),
            sensitive_markers=list(data.get("sensitive_markers", [])),
            payload_classes={
                k: set(v) for k, v in data.get("payload_classes", {}).items()
            },
            requests_per_second=float(
                data.get("rate_limit", {}).get("requests_per_second", 5)
            ),
            burst=int(data.get("rate_limit", {}).get("burst", 10)),
        )

    @property
    def all_allowed_hosts(self) -> set[str]:
        return self.allowed_hosts | self.canary_allowed_hosts


@dataclass
class _RateWindow:
    tokens: float
    last_refill: float = field(default_factory=time.monotonic)


class RateLimiter:
    """Simple per-target token-bucket limiter, shared across a job's tool calls."""

    def __init__(self) -> None:
        self._buckets: dict[str, _RateWindow] = {}

    def check(self, target_id: str, manifest: TargetManifest) -> None:
        now = time.monotonic()
        bucket = self._buckets.setdefault(
            target_id, _RateWindow(tokens=manifest.burst, last_refill=now)
        )
        elapsed = now - bucket.last_refill
        bucket.tokens = min(manifest.burst, bucket.tokens + elapsed * manifest.requests_per_second)
        bucket.last_refill = now
        if bucket.tokens < 1:
            raise PolicyViolation(
                f"rate limit exceeded for target '{target_id}' "
                f"({manifest.requests_per_second} req/s, burst {manifest.burst})"
            )
        bucket.tokens -= 1


def check_host_allowed(url: str, manifest: TargetManifest) -> None:
    """Gap 1: enforced on every call, not once per job."""
    host = urlparse(url).netloc
    if not host:
        raise PolicyViolation(f"could not parse host from URL: {url!r}")
    if host not in manifest.all_allowed_hosts:
        raise PolicyViolation(
            f"host '{host}' is not in target '{manifest.target_id}' allowlist "
            f"{sorted(manifest.all_allowed_hosts)}"
        )


def check_payload_class_allowed(
    category: str, payload_class: str, manifest: TargetManifest
) -> None:
    """Required for state-changing tests (Gap 1)."""
    allowed = manifest.payload_classes.get(category)
    if allowed is None:
        raise PolicyViolation(f"unknown category '{category}' for target '{manifest.target_id}'")
    if payload_class not in allowed:
        raise PolicyViolation(
            f"payload class '{payload_class}' not allowed for category '{category}' "
            f"(allowed: {sorted(allowed)})"
        )
