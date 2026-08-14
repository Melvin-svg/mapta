"""Recon Agent (§6.1): deterministic initial discovery before the Coordinator
starts hypothesis-driven testing. Runs once at the start of RECON state.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from storage import evidence_store
from tools.registry import ToolRegistry

# Small, fixed probe list for a first pass against Juice Shop-shaped targets.
# This is intentionally not a general-purpose crawler — the Coordinator's
# Web Agent takes over exploratory testing after this initial sweep.
COMMON_PATHS = [
    "/",
    "/rest/products/search",
    "/rest/user/whoami",
    "/api/Users",
    "/ftp",
    "/robots.txt",
    "/rest/admin/application-configuration",
]


def run_recon(session: Session, *, job_id: str, base_url: str, registry: ToolRegistry) -> list[str]:
    """Returns the list of newly created Evidence IDs."""
    evidence_ids: list[str] = []

    for path in COMMON_PATHS:
        url = base_url.rstrip("/") + path
        result = registry.invoke("http_request", url=url, method="GET")
        if not result.ok:
            continue

        obs = evidence_store.record_observation(
            session,
            job_id=job_id,
            type="recon_observation",
            target=path,
            payload=result.data,
            confidence=0.6 if result.data.get("status_code", 404) < 400 else 0.2,
        )

        if result.data.get("status_code", 404) < 400:
            ev = evidence_store.record_evidence(
                session,
                job_id=job_id,
                category="recon",
                summary=f"{path} reachable (HTTP {result.data['status_code']})",
                detail=result.data,
                observation_id=obs.id,
            )
            evidence_ids.append(ev.id)

    return evidence_ids
