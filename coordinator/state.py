"""Explicit state machine (§9) + budget/early-stop tracking (§10, reviewed
plan §25.2 Gap 4).

Gap 4 fix, concretely:
  - each test step is normalized into a signature = sha256(tool + target +
    payload_class); `repeated_strategy_limit` counts repeats of that exact
    signature, not just "the Coordinator tried something again"
  - "no progress" is defined as N consecutive steps that added zero new rows
    to the evidence store — not N consecutive steps of any kind
"""
from __future__ import annotations

import hashlib
import time
from dataclasses import dataclass, field
from enum import Enum


class AssessmentState(str, Enum):
    INITIALIZE = "INITIALIZE"
    RECON = "RECON"
    HYPOTHESIS = "HYPOTHESIS"
    TEST = "TEST"
    OBSERVE = "OBSERVE"
    EVIDENCE = "EVIDENCE"
    CANDIDATE = "CANDIDATE"
    VALIDATE = "VALIDATE"
    REPORT = "REPORT"
    RETRY = "RETRY"
    DONE = "DONE"


# Legal transitions per §9's diagram.
_ALLOWED_TRANSITIONS: dict[AssessmentState, set[AssessmentState]] = {
    AssessmentState.INITIALIZE: {AssessmentState.RECON},
    AssessmentState.RECON: {AssessmentState.HYPOTHESIS},
    AssessmentState.HYPOTHESIS: {AssessmentState.TEST},
    AssessmentState.TEST: {AssessmentState.OBSERVE},
    AssessmentState.OBSERVE: {AssessmentState.EVIDENCE},
    AssessmentState.EVIDENCE: {AssessmentState.CANDIDATE},
    AssessmentState.CANDIDATE: {AssessmentState.VALIDATE},
    AssessmentState.VALIDATE: {AssessmentState.REPORT, AssessmentState.RETRY},
    AssessmentState.RETRY: {AssessmentState.HYPOTHESIS, AssessmentState.DONE},
    AssessmentState.REPORT: {AssessmentState.DONE},
    AssessmentState.DONE: set(),
}


class BudgetExceeded(Exception):
    pass


class InvalidTransition(Exception):
    pass


def strategy_signature(tool: str, target: str, payload_class: str | None) -> str:
    raw = f"{tool}|{target}|{payload_class or ''}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


@dataclass
class Budget:
    max_tool_calls: int = 30
    max_seconds: float = 300.0
    max_retries: int = 5
    no_progress_steps: int = 5
    repeated_strategy_limit: int = 3

    tool_calls: int = 0
    retries: int = 0
    started_at: float = field(default_factory=time.monotonic)
    no_progress_streak: int = 0
    _strategy_counts: dict[str, int] = field(default_factory=dict)

    def record_tool_call(self) -> None:
        self.tool_calls += 1
        if self.tool_calls > self.max_tool_calls:
            raise BudgetExceeded(f"max_tool_calls ({self.max_tool_calls}) exceeded")
        if (time.monotonic() - self.started_at) > self.max_seconds:
            raise BudgetExceeded(f"max_seconds ({self.max_seconds}) exceeded")

    def record_strategy(self, signature: str) -> None:
        count = self._strategy_counts.get(signature, 0) + 1
        self._strategy_counts[signature] = count
        if count > self.repeated_strategy_limit:
            raise BudgetExceeded(
                f"strategy '{signature}' repeated {count} times "
                f"(limit {self.repeated_strategy_limit})"
            )

    def record_progress(self, *, new_evidence_count: int) -> None:
        if new_evidence_count > 0:
            self.no_progress_streak = 0
        else:
            self.no_progress_streak += 1
            if self.no_progress_streak >= self.no_progress_steps:
                raise BudgetExceeded(
                    f"no progress for {self.no_progress_streak} consecutive steps "
                    f"(limit {self.no_progress_steps})"
                )

    def record_retry(self) -> None:
        self.retries += 1
        if self.retries > self.max_retries:
            raise BudgetExceeded(f"max_retries ({self.max_retries}) exceeded")


@dataclass
class AssessmentStateMachine:
    state: AssessmentState = AssessmentState.INITIALIZE
    budget: Budget = field(default_factory=Budget)

    def transition(self, to_state: AssessmentState) -> None:
        allowed = _ALLOWED_TRANSITIONS.get(self.state, set())
        if to_state not in allowed:
            raise InvalidTransition(f"{self.state} -> {to_state} is not a legal transition")
        self.state = to_state

    def is_terminal(self) -> bool:
        return self.state == AssessmentState.DONE
