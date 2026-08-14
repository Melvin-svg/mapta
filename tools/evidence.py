"""`evidence_query` tool — lets the Coordinator read back structured evidence
records for the current job instead of re-deriving them from raw transcripts
(reviewed plan §25.2 Gap 6).
"""
from __future__ import annotations

from typing import Any

from sqlalchemy.orm import Session

from storage.models import Evidence


def make_evidence_query(session: Session, job_id: str):
    def evidence_query(
        *,
        url: str | None = None,
        category: str | None = None,
        payload_class: str | None = None,
        limit: int = 20,
        **_: Any,
    ) -> dict[str, Any]:
        q = session.query(Evidence).filter(Evidence.job_id == job_id)
        if category:
            q = q.filter(Evidence.category == category)
        rows = q.order_by(Evidence.created_at.desc()).limit(limit).all()
        return {
            "count": len(rows),
            "evidence": [
                {
                    "id": r.id,
                    "category": r.category,
                    "summary": r.summary,
                    "detail": r.detail,
                    "created_at": r.created_at.isoformat(),
                }
                for r in rows
            ],
        }

    return evidence_query
