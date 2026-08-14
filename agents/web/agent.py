"""Web Agent (§6.2): executes a single Coordinator-directed tool call against
the target and records the result as a structured observation + evidence
record. The Coordinator LLM decides *what* to test (via coordinator/planner);
this module is the execution + recording boundary — it never talks to the LLM
directly.
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from storage import evidence_store
from tools.registry import ToolRegistry, ToolCallResult


def execute_web_test(
    session: Session,
    *,
    job_id: str,
    registry: ToolRegistry,
    tool_name: str,
    tool_input: dict[str, Any],
    category: str,
) -> tuple[ToolCallResult, str | None]:
    """Runs one tool call and, if it succeeds, records an Observation +
    Evidence pair. Returns (tool_result, evidence_id_or_None)."""
    result = registry.invoke(tool_name, **tool_input)

    if not result.ok:
        return result, None

    obs = evidence_store.record_observation(
        session,
        job_id=job_id,
        type=f"{category}_test",
        target=tool_input.get("url", ""),
        payload=result.data,
        confidence=0.5,
    )

    ev = evidence_store.record_evidence(
        session,
        job_id=job_id,
        category=category,
        summary=f"{tool_name} against {tool_input.get('url', '?')}",
        detail=result.data,
        observation_id=obs.id,
    )

    return result, ev.id
