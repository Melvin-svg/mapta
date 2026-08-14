"""Controlled tool registry (§4.1).

The Coordinator LLM decides *what* tool it wants; this registry decides
*whether and how* that tool actually executes. Every call is routed through
the policy layer (sandbox/policies.py) before the underlying tool function
runs — this is where Gap 1 (per-call allowlist enforcement) is wired in.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable

from sandbox.policies import (
    PolicyViolation,
    RateLimiter,
    TargetManifest,
    check_host_allowed,
    check_payload_class_allowed,
)


@dataclass
class ToolCallResult:
    ok: bool
    tool_name: str
    data: dict[str, Any] | None = None
    error: str | None = None


# A registered tool declares whether it's read-only or state-changing, and
# whether it requires a (category, payload_class) pair for the payload-class
# check to run.
@dataclass
class ToolSpec:
    name: str
    fn: Callable[..., dict[str, Any]]
    state_changing: bool = False
    requires_payload_class: bool = False


class ToolRegistry:
    def __init__(self, manifest: TargetManifest) -> None:
        self._manifest = manifest
        self._tools: dict[str, ToolSpec] = {}
        self._rate_limiter = RateLimiter()

    def register(self, spec: ToolSpec) -> None:
        self._tools[spec.name] = spec

    def available_tools(self) -> list[str]:
        return sorted(self._tools)

    def invoke(
        self,
        tool_name: str,
        *,
        url: str | None = None,
        category: str | None = None,
        payload_class: str | None = None,
        **kwargs: Any,
    ) -> ToolCallResult:
        spec = self._tools.get(tool_name)
        if spec is None:
            return ToolCallResult(ok=False, tool_name=tool_name, error=f"unknown tool '{tool_name}'")

        try:
            self._rate_limiter.check(self._manifest.target_id, self._manifest)

            if url is not None:
                check_host_allowed(url, self._manifest)

            if spec.requires_payload_class:
                if category is None or payload_class is None:
                    raise PolicyViolation(
                        f"tool '{tool_name}' requires category and payload_class "
                        "for state-changing tests"
                    )
                check_payload_class_allowed(category, payload_class, self._manifest)

            data = spec.fn(url=url, category=category, payload_class=payload_class, **kwargs)
            return ToolCallResult(ok=True, tool_name=tool_name, data=data)
        except PolicyViolation as exc:
            return ToolCallResult(ok=False, tool_name=tool_name, error=str(exc))
