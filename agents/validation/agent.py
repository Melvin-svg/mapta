"""Validation Agent (§7) — the core differentiator. Every candidate finding
must pass a concrete, machine-checkable oracle for its category before it can
become a reported finding (reviewed plan §25.2 Gap 2). LLM judgment never
decides PASS/FAIL by itself; each oracle below returns a boolean derived from
an observable side effect.
"""
from __future__ import annotations

import re
import time
import uuid
from dataclasses import dataclass
from typing import Any, Callable

import httpx

from sandbox.policies import TargetManifest
from tools.browser import browser_action


@dataclass
class ValidationResult:
    passed: bool
    detail: dict[str, Any]


def validate_xss(*, url: str, manifest: TargetManifest, **_: Any) -> ValidationResult:
    """PASS = headless browser confirms the injected script actually executed
    in the DOM, not merely that it was reflected in the response body."""
    result = browser_action(url=url)
    passed = bool(result.get("xss_executed"))
    return ValidationResult(passed=passed, detail=result)


def validate_ssrf(
    *, canary_base_url: str, token: str, timeout_s: float = 10.0, **_: Any
) -> ValidationResult:
    """PASS = the canary/OOB-callback container recorded an inbound request
    tagged with this assessment's token within the wait window."""
    deadline = time.monotonic() + timeout_s
    hit_count = 0
    hits: list[dict] = []
    while time.monotonic() < deadline:
        resp = httpx.get(f"{canary_base_url.rstrip('/')}/check/{token}", timeout=5.0)
        resp.raise_for_status()
        data = resp.json()
        hit_count = data["hit_count"]
        hits = data["hits"]
        if hit_count > 0:
            break
        time.sleep(1.0)
    return ValidationResult(passed=hit_count > 0, detail={"hit_count": hit_count, "hits": hits})


def validate_injection(
    *,
    baseline_ms: float,
    delayed_ms: float,
    canary_base_url: str | None = None,
    token: str | None = None,
    delay_threshold_ms: float = 3000.0,
    **_: Any,
) -> ValidationResult:
    """PASS via either signal: (a) an OOB canary hit (same mechanism as SSRF),
    or (b) a time-based differential response exceeding the injected delay
    threshold, which is hard to produce by chance."""
    if canary_base_url and token:
        oob = validate_ssrf(canary_base_url=canary_base_url, token=token, timeout_s=5.0)
        if oob.passed:
            return ValidationResult(passed=True, detail={"mode": "oob", **oob.detail})

    delta = delayed_ms - baseline_ms
    passed = delta >= delay_threshold_ms
    return ValidationResult(
        passed=passed,
        detail={"mode": "timing", "baseline_ms": baseline_ms, "delayed_ms": delayed_ms, "delta_ms": delta},
    )


def validate_authorization(
    *,
    authorized_response: dict[str, Any],
    unauthorized_response: dict[str, Any],
    **_: Any,
) -> ValidationResult:
    """PASS = the response obtained without proper authorization is
    materially identical (same status class, overlapping body) to the
    response obtained with proper authorization for the same resource —
    i.e. the boundary did not actually block the unauthorized request."""
    auth_status = authorized_response.get("status_code")
    unauth_status = unauthorized_response.get("status_code")

    same_status_class = (auth_status is not None and unauth_status is not None
                          and auth_status // 100 == unauth_status // 100 == 2)
    body_overlap = _body_similarity(
        authorized_response.get("body", ""), unauthorized_response.get("body", "")
    )
    passed = same_status_class and body_overlap > 0.8
    return ValidationResult(
        passed=passed,
        detail={
            "authorized_status": auth_status,
            "unauthorized_status": unauth_status,
            "body_similarity": body_overlap,
        },
    )


def validate_info_exposure(*, body: str, manifest: TargetManifest, **_: Any) -> ValidationResult:
    """PASS = a pre-registered sensitive marker string is present in the
    response body — not a generic 'looks sensitive' judgment."""
    matched = [m for m in manifest.sensitive_markers if m in body]
    return ValidationResult(passed=len(matched) > 0, detail={"matched_markers": matched})


def validate_misconfiguration(
    *, status_code: int, body: str, expected_markers: list[str] | None = None, **_: Any
) -> ValidationResult:
    """PASS = a debug/admin endpoint that should be gated returned 2xx with
    content matching an expected marker (e.g. config JSON, stack trace)."""
    markers = expected_markers or []
    matched = [m for m in markers if m in body]
    passed = 200 <= status_code < 300 and (not markers or len(matched) > 0)
    return ValidationResult(passed=passed, detail={"status_code": status_code, "matched_markers": matched})


def _body_similarity(a: str, b: str) -> float:
    if not a and not b:
        return 1.0
    if not a or not b:
        return 0.0
    set_a, set_b = set(a.split()), set(b.split())
    if not set_a or not set_b:
        return 0.0
    return len(set_a & set_b) / len(set_a | set_b)


ORACLES: dict[str, Callable[..., ValidationResult]] = {
    "xss": validate_xss,
    "ssrf": validate_ssrf,
    "injection": validate_injection,
    "authorization": validate_authorization,
    "info_exposure": validate_info_exposure,
    "misconfiguration": validate_misconfiguration,
}


def new_canary_token() -> str:
    return uuid.uuid4().hex


def validate(category: str, **kwargs: Any) -> ValidationResult:
    oracle = ORACLES.get(category)
    if oracle is None:
        raise ValueError(f"no validation oracle registered for category '{category}'")
    return oracle(**kwargs)
