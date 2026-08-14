"""SQLAlchemy models for the core assessment loop.

Evidence schema follows the reviewed plan §8 example: a finding references a
flat list of evidence IDs. Typed-edge relationships (supports/contradicts/
refines/supersedes) and branch-on-retry structure (§25.2 Gap 3) are deferred
to Phase 6 — this is intentionally the simpler v1 shape.
"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone

from sqlalchemy import (
    JSON,
    DateTime,
    Float,
    ForeignKey,
    Integer,
    String,
    Text,
)
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column, relationship


def _uuid() -> str:
    return str(uuid.uuid4())


def _now() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class Job(Base):
    """One assessment run (§5 sandbox lifecycle)."""

    __tablename__ = "jobs"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    target_id: Mapped[str] = mapped_column(String)
    state: Mapped[str] = mapped_column(String, default="INITIALIZE")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    # Budget consumption, tracked live (§10 + Gap 4)
    tool_calls: Mapped[int] = mapped_column(Integer, default=0)
    retries: Mapped[int] = mapped_column(Integer, default=0)
    llm_input_tokens: Mapped[int] = mapped_column(Integer, default=0)
    llm_output_tokens: Mapped[int] = mapped_column(Integer, default=0)
    no_progress_streak: Mapped[int] = mapped_column(Integer, default=0)

    observations: Mapped[list["Observation"]] = relationship(back_populates="job")
    evidence: Mapped[list["Evidence"]] = relationship(back_populates="job")
    findings: Mapped[list["Finding"]] = relationship(back_populates="job")
    transitions: Mapped[list["Transition"]] = relationship(back_populates="job")


class Transition(Base):
    """One state-machine transition (§9): state/observation/action/result/budget."""

    __tablename__ = "transitions"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String, ForeignKey("jobs.id"))
    from_state: Mapped[str] = mapped_column(String)
    to_state: Mapped[str] = mapped_column(String)
    action: Mapped[str] = mapped_column(String)
    strategy_signature: Mapped[str | None] = mapped_column(String, nullable=True)
    result: Mapped[str] = mapped_column(Text)
    tool_calls_consumed: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    job: Mapped[Job] = relationship(back_populates="transitions")


class Observation(Base):
    """Raw structured output of a recon/web agent tool call (§6.1)."""

    __tablename__ = "observations"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String, ForeignKey("jobs.id"))
    type: Mapped[str] = mapped_column(String)
    target: Mapped[str] = mapped_column(String)
    payload: Mapped[dict] = mapped_column(JSON)
    confidence: Mapped[float] = mapped_column(Float, default=0.0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    job: Mapped[Job] = relationship(back_populates="observations")


class Evidence(Base):
    """Structured evidence record (§8). Only these cross the agent/Coordinator
    boundary — never raw tool transcripts (Gap 6)."""

    __tablename__ = "evidence"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String, ForeignKey("jobs.id"))
    observation_id: Mapped[str | None] = mapped_column(
        String, ForeignKey("observations.id"), nullable=True
    )
    category: Mapped[str] = mapped_column(String)
    summary: Mapped[str] = mapped_column(Text)
    detail: Mapped[dict] = mapped_column(JSON)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)

    job: Mapped[Job] = relationship(back_populates="evidence")


class Finding(Base):
    """Candidate finding → validation result (§7, §8)."""

    __tablename__ = "findings"

    id: Mapped[str] = mapped_column(String, primary_key=True, default=_uuid)
    job_id: Mapped[str] = mapped_column(String, ForeignKey("jobs.id"))
    category: Mapped[str] = mapped_column(String)
    hypothesis: Mapped[str] = mapped_column(Text)
    evidence_ids: Mapped[list[str]] = mapped_column(JSON, default=list)
    status: Mapped[str] = mapped_column(String, default="candidate")  # candidate|passed|failed
    validation_evidence_id: Mapped[str | None] = mapped_column(String, nullable=True)
    validation_detail: Mapped[dict | None] = mapped_column(JSON, nullable=True)
    retry_count: Mapped[int] = mapped_column(Integer, default=0)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=_now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=_now, onupdate=_now)

    job: Mapped[Job] = relationship(back_populates="findings")
