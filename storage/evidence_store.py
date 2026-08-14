"""Append-only evidence store API.

Agents write only structured records here — never raw tool transcripts — so
context growth stays bounded across a long multi-agent assessment (reviewed
plan §25.2 Gap 6). The Coordinator reads back through this module, not
through agent-internal state.
"""
from __future__ import annotations

from sqlalchemy.orm import Session

from storage.models import Evidence, Finding, Job, Observation, Transition


def record_observation(
    session: Session,
    *,
    job_id: str,
    type: str,
    target: str,
    payload: dict,
    confidence: float = 0.0,
) -> Observation:
    obs = Observation(
        job_id=job_id, type=type, target=target, payload=payload, confidence=confidence
    )
    session.add(obs)
    session.flush()
    return obs


def record_evidence(
    session: Session,
    *,
    job_id: str,
    category: str,
    summary: str,
    detail: dict,
    observation_id: str | None = None,
) -> Evidence:
    ev = Evidence(
        job_id=job_id,
        observation_id=observation_id,
        category=category,
        summary=summary,
        detail=detail,
    )
    session.add(ev)
    session.flush()
    return ev


def open_finding(
    session: Session,
    *,
    job_id: str,
    category: str,
    hypothesis: str,
    evidence_ids: list[str],
) -> Finding:
    finding = Finding(
        job_id=job_id,
        category=category,
        hypothesis=hypothesis,
        evidence_ids=evidence_ids,
        status="candidate",
    )
    session.add(finding)
    session.flush()
    return finding


def record_validation_result(
    session: Session,
    *,
    finding: Finding,
    passed: bool,
    validation_evidence_id: str | None,
    detail: dict,
) -> Finding:
    finding.status = "passed" if passed else "failed"
    finding.validation_evidence_id = validation_evidence_id
    finding.validation_detail = detail
    session.add(finding)
    session.flush()
    return finding


def append_finding_evidence(session: Session, finding: Finding, evidence_id: str) -> Finding:
    finding.evidence_ids = [*finding.evidence_ids, evidence_id]
    session.add(finding)
    session.flush()
    return finding


def record_transition(
    session: Session,
    *,
    job_id: str,
    from_state: str,
    to_state: str,
    action: str,
    result: str,
    strategy_signature: str | None = None,
    tool_calls_consumed: int = 0,
) -> Transition:
    t = Transition(
        job_id=job_id,
        from_state=from_state,
        to_state=to_state,
        action=action,
        result=result,
        strategy_signature=strategy_signature,
        tool_calls_consumed=tool_calls_consumed,
    )
    session.add(t)
    session.flush()
    return t


def evidence_count_since(session: Session, job_id: str, after_transition_count: int) -> int:
    """Used by the no-progress detector: how many evidence rows exist for this
    job right now. Callers diff this against a prior snapshot rather than this
    function tracking time itself."""
    return (
        session.query(Evidence)
        .filter(Evidence.job_id == job_id)
        .count()
    )


def get_job(session: Session, job_id: str) -> Job | None:
    return session.get(Job, job_id)
