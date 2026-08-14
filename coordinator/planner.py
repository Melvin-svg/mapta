"""Claude API tool-use wrapper for the Coordinator's hypothesis/next-step
selection. Kept thin and stateless — coordinator/agent.py owns the message
history and the state machine.
"""
from __future__ import annotations

import os
from typing import Any

import anthropic

MODEL = os.environ.get("ANTHROPIC_MODEL", "claude-sonnet-5")

# Tool schemas exposed to the Coordinator. Names map 1:1 to tools registered
# in tools/registry.py — the LLM only ever sees this schema, never raw
# Python callables.
COORDINATOR_TOOLS: list[dict[str, Any]] = [
    {
        "name": "http_request",
        "description": "Issue an HTTP request against an in-scope host.",
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "method": {"type": "string", "enum": ["GET", "POST", "PUT", "DELETE"]},
                "headers": {"type": "object"},
                "body": {"type": "string"},
                "category": {"type": "string"},
                "payload_class": {"type": "string"},
            },
            "required": ["url", "method"],
        },
    },
    {
        "name": "browser_action",
        "description": (
            "Load a URL in a headless browser. Use this to check whether an injected "
            "payload actually executes as script (XSS oracle), not just whether it is "
            "reflected in the response body."
        ),
        "input_schema": {
            "type": "object",
            "properties": {
                "url": {"type": "string"},
                "category": {"type": "string"},
                "payload_class": {"type": "string"},
            },
            "required": ["url"],
        },
    },
    {
        "name": "evidence_query",
        "description": "Read back structured evidence already recorded for this job.",
        "input_schema": {
            "type": "object",
            "properties": {
                "category": {"type": "string"},
                "limit": {"type": "integer"},
            },
        },
    },
]


def get_client() -> anthropic.Anthropic:
    return anthropic.Anthropic()


def next_step(
    client: anthropic.Anthropic,
    system_prompt: str,
    messages: list[dict[str, Any]],
    *,
    max_tokens: int = 1024,
) -> anthropic.types.Message:
    return client.messages.create(
        model=MODEL,
        max_tokens=max_tokens,
        system=system_prompt,
        tools=COORDINATOR_TOOLS,
        messages=messages,
    )
