"""Coordinator: runs the explicit state machine (§9) end to end for one job,
delegating to Recon/Web/Validation agents and gating every candidate finding
through a concrete oracle before it can be reported (§7, Gap 2).

This is deliberately not an open agentic loop — every step is a logged
transition (state/observation/action/result/budget, §9) and every budget
check (Gap 4) can stop the run early with a partial report rather than an
unhandled error.
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Any

from sqlalchemy.orm import Session

from agents.recon.agent import run_recon
from agents.validation.agent import ValidationResult, new_canary_token, validate
from agents.web.agent import execute_web_test
from coordinator.planner import get_client, next_step
from coordinator.prompts.system import build_system_prompt
from coordinator.state import (
    AssessmentState,
    AssessmentStateMachine,
    Budget,
    BudgetExceeded,
    strategy_signature,
)
from sandbox.policies import TargetManifest
from storage import evidence_store
from storage.models import Job
from tools.browser import browser_action
from tools.evidence import make_evidence_query
from tools.http import http_request
from tools.registry import ToolRegistry, ToolSpec


@dataclass
class AssessmentReport:
    job_id: str
    findings: list[dict[str, Any]] = field(default_factory=list)
    stopped_reason: str = "completed"


class Coordinator:
    def __init__(
        self,
        session: Session,
        *,
        job: Job,
        manifest: TargetManifest,
        base_url: str,
        canary_base_url: str | None = None,
    ) -> None:
        self.session = session
        self.job = job
        self.manifest = manifest
        self.base_url = base_url
        self.canary_base_url = canary_base_url or os.environ.get("CANARY_BASE_URL")

        self.sm = AssessmentStateMachine(
            budget=Budget(
                max_tool_calls=int(os.environ.get("MAX_TOOL_CALLS", 30)),
                max_seconds=float(os.environ.get("MAX_SECONDS", 300)),
                max_retries=int(os.environ.get("MAX_RETRIES", 5)),
                no_progress_steps=int(os.environ.get("NO_PROGRESS_STEPS", 5)),
                repeated_strategy_limit=int(os.environ.get("REPEATED_STRATEGY_LIMIT", 3)),
            )
        )

        self.registry = ToolRegistry(manifest)
        self.registry.register(ToolSpec(name="http_request", fn=http_request))
        self.registry.register(ToolSpec(name="browser_action", fn=browser_action))
        self.registry.register(
            ToolSpec(name="evidence_query", fn=make_evidence_query(session, job.id))
        )

        self.llm_client = get_client()
        self.system_prompt = build_system_prompt(manifest)
        self.messages: list[dict[str, Any]] = []

    def _log(self, *, to_state: AssessmentState, action: str, result: str, signature: str | None = None, calls: int = 0) -> None:
        evidence_store.record_transition(
            self.session,
            job_id=self.job.id,
            from_state=self.sm.state.value,
            to_state=to_state.value,
            action=action,
            result=result,
            strategy_signature=signature,
            tool_calls_consumed=calls,
        )
        self.sm.transition(to_state)

    def run(self) -> AssessmentReport:
        report = AssessmentReport(job_id=self.job.id)
        try:
            self._run_recon()
            self._run_hypothesis_loop(report)
        except BudgetExceeded as exc:
            report.stopped_reason = f"budget_exceeded: {exc}"
        return report

    def _run_recon(self) -> None:
        evidence_ids = run_recon(
            self.session, job_id=self.job.id, base_url=self.base_url, registry=self.registry
        )
        self._log(
            to_state=AssessmentState.RECON,
            action="run_recon",
            result=f"{len(evidence_ids)} evidence records",
        )

    def _run_hypothesis_loop(self, report: AssessmentReport) -> None:
        self.sm.transition(AssessmentState.HYPOTHESIS)
        self.messages.append(
            {
                "role": "user",
                "content": (
                    "Begin the assessment. Recon has completed; use evidence_query to "
                    "review what was found, then propose and test your first hypothesis."
                ),
            }
        )

        while True:
            self.sm.state = AssessmentState.HYPOTHESIS
            response = next_step(self.llm_client, self.system_prompt, self.messages)
            self.job.llm_input_tokens += response.usage.input_tokens
            self.job.llm_output_tokens += response.usage.output_tokens

            self.messages.append({"role": "assistant", "content": response.content})

            tool_uses = [b for b in response.content if b.type == "tool_use"]
            text_blocks = [b for b in response.content if b.type == "text"]

            if any("DONE" in b.text.upper() for b in text_blocks) and not tool_uses:
                self._log(to_state=AssessmentState.REPORT, action="coordinator_done", result="LLM signaled DONE")
                break

            if not tool_uses:
                # Hypothesis statement only, no tool call yet — prompt for the test.
                self.messages.append(
                    {
                        "role": "user",
                        "content": "Noted. Now issue the tool call to test that hypothesis.",
                    }
                )
                continue

            tool_use = tool_uses[0]
            self._handle_tool_call(tool_use, report)

            if self.sm.budget.tool_calls >= self.sm.budget.max_tool_calls:
                report.stopped_reason = "max_tool_calls reached"
                break

    def _handle_tool_call(self, tool_use, report: AssessmentReport) -> None:
        self.sm.transition(AssessmentState.TEST)
        tool_name = tool_use.name
        tool_input = dict(tool_use.input)
        category = tool_input.get("category", "uncategorized")
        payload_class = tool_input.get("payload_class")

        signature = strategy_signature(tool_name, tool_input.get("url", ""), payload_class)

        before_evidence = evidence_store.evidence_count_since(self.session, self.job.id, 0)

        try:
            self.sm.budget.record_tool_call()
            self.sm.budget.record_strategy(signature)
        except BudgetExceeded:
            self._log(
                to_state=AssessmentState.RETRY,
                action=f"{tool_name} (budget rejected)",
                result="budget exceeded",
                signature=signature,
            )
            raise

        self.job.tool_calls = self.sm.budget.tool_calls
        self.sm.transition(AssessmentState.OBSERVE)

        result, evidence_id = execute_web_test(
            self.session,
            job_id=self.job.id,
            registry=self.registry,
            tool_name=tool_name,
            tool_input=tool_input,
            category=category,
        )

        self.sm.transition(AssessmentState.EVIDENCE)
        after_evidence = evidence_store.evidence_count_since(self.session, self.job.id, 0)
        self.sm.budget.record_progress(new_evidence_count=after_evidence - before_evidence)
        self.job.no_progress_streak = self.sm.budget.no_progress_streak

        tool_result_content = {
            "type": "tool_result",
            "tool_use_id": tool_use.id,
            "content": str(result.data if result.ok else {"error": result.error}),
        }
        self.messages.append({"role": "user", "content": [tool_result_content]})

        self._log(
            to_state=AssessmentState.EVIDENCE,
            action=f"{tool_name} category={category}",
            result="ok" if result.ok else f"error: {result.error}",
            signature=signature,
            calls=1,
        )

        if not result.ok or evidence_id is None:
            self.sm.transition(AssessmentState.HYPOTHESIS)
            return

        if category in ("recon", "uncategorized"):
            self.sm.transition(AssessmentState.HYPOTHESIS)
            return

        self._open_and_validate_candidate(category, tool_input, result.data, evidence_id, report)

    def _open_and_validate_candidate(
        self,
        category: str,
        tool_input: dict[str, Any],
        tool_data: dict[str, Any],
        evidence_id: str,
        report: AssessmentReport,
    ) -> None:
        self.sm.transition(AssessmentState.CANDIDATE)
        finding = evidence_store.open_finding(
            self.session,
            job_id=self.job.id,
            category=category,
            hypothesis=f"{category} test against {tool_input.get('url', '?')}",
            evidence_ids=[evidence_id],
        )

        self.sm.transition(AssessmentState.VALIDATE)
        validation = self._run_oracle(category, tool_input, tool_data)

        evidence_store.record_validation_result(
            self.session,
            finding=finding,
            passed=validation.passed,
            validation_evidence_id=None,
            detail=validation.detail,
        )

        if validation.passed:
            self._log(to_state=AssessmentState.REPORT, action=f"validate {category}", result="PASS")
            report.findings.append(
                {
                    "finding_id": finding.id,
                    "category": category,
                    "status": "passed",
                    "detail": validation.detail,
                }
            )
            self.sm.transition(AssessmentState.HYPOTHESIS)
            return

        self.sm.transition(AssessmentState.RETRY)
        try:
            self.sm.budget.record_retry()
        except BudgetExceeded:
            self._log(to_state=AssessmentState.DONE, action="retry budget exhausted", result="stopping")
            raise

        finding.retry_count += 1
        self.session.add(finding)
        self._log(to_state=AssessmentState.HYPOTHESIS, action=f"validate {category}", result="FAIL, retrying")

    def _run_oracle(self, category: str, tool_input: dict[str, Any], tool_data: dict[str, Any]) -> ValidationResult:
        url = tool_input.get("url", "")

        if category == "xss":
            return validate("xss", url=url, manifest=self.manifest)

        if category == "ssrf":
            token = new_canary_token()
            return validate(
                "ssrf", canary_base_url=self.canary_base_url, token=token, timeout_s=8.0
            )

        if category == "injection":
            return validate(
                "injection",
                baseline_ms=tool_data.get("elapsed_ms", 0.0),
                delayed_ms=tool_data.get("elapsed_ms", 0.0),
            )

        if category == "info_exposure":
            return validate("info_exposure", body=tool_data.get("body", ""), manifest=self.manifest)

        if category == "misconfiguration":
            return validate(
                "misconfiguration",
                status_code=tool_data.get("status_code", 0),
                body=tool_data.get("body", ""),
            )

        if category == "authorization":
            # Requires a paired authorized/unauthorized comparison; without a
            # second observation this cannot pass — fail closed.
            return ValidationResult(
                passed=False,
                detail={"reason": "authorization oracle requires a paired comparison request"},
            )

        return ValidationResult(passed=False, detail={"reason": f"no oracle wired for '{category}'"})
