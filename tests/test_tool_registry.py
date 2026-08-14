import os
import textwrap

import pytest

from sandbox.policies import PolicyViolation, TargetManifest
from tools.registry import ToolRegistry, ToolSpec


@pytest.fixture
def manifest(tmp_path):
    manifest_yaml = textwrap.dedent(
        """
        target_id: test-target
        allowed_hosts:
          - localhost:3000
        categories: [xss, injection]
        sensitive_markers: ["SECRET"]
        payload_classes:
          xss:
            - reflected_script_tag
          injection:
            - sql_boolean
        rate_limit:
          requests_per_second: 2
          burst: 2
        """
    )
    path = tmp_path / "manifest.yaml"
    path.write_text(manifest_yaml)
    return TargetManifest.load(path)


def _fake_tool(**kwargs):
    return {"ok": True, "kwargs": kwargs}


def test_rejects_out_of_allowlist_host(manifest):
    registry = ToolRegistry(manifest)
    registry.register(ToolSpec(name="http_request", fn=_fake_tool))

    result = registry.invoke("http_request", url="http://evil.example.com/steal")

    assert result.ok is False
    assert "not in target" in result.error


def test_allows_in_allowlist_host(manifest):
    registry = ToolRegistry(manifest)
    registry.register(ToolSpec(name="http_request", fn=_fake_tool))

    result = registry.invoke("http_request", url="http://localhost:3000/search")

    assert result.ok is True


def test_rejects_disallowed_payload_class(manifest):
    registry = ToolRegistry(manifest)
    registry.register(ToolSpec(name="http_request", fn=_fake_tool, requires_payload_class=True))

    result = registry.invoke(
        "http_request",
        url="http://localhost:3000/search",
        category="xss",
        payload_class="sql_boolean",  # wrong category's payload class
    )

    assert result.ok is False
    assert "not allowed for category" in result.error


def test_allows_valid_payload_class(manifest):
    registry = ToolRegistry(manifest)
    registry.register(ToolSpec(name="http_request", fn=_fake_tool, requires_payload_class=True))

    result = registry.invoke(
        "http_request",
        url="http://localhost:3000/search",
        category="xss",
        payload_class="reflected_script_tag",
    )

    assert result.ok is True


def test_rate_limit_enforced(manifest):
    registry = ToolRegistry(manifest)
    registry.register(ToolSpec(name="http_request", fn=_fake_tool))

    results = [
        registry.invoke("http_request", url="http://localhost:3000/x")
        for _ in range(5)
    ]

    assert any(r.ok is False and "rate limit" in (r.error or "") for r in results)


def test_unknown_tool_rejected(manifest):
    registry = ToolRegistry(manifest)
    result = registry.invoke("nonexistent_tool", url="http://localhost:3000/x")
    assert result.ok is False
    assert "unknown tool" in result.error
