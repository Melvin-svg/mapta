import textwrap
from types import SimpleNamespace

import pytest

import agents.validation.agent as validation_agent
from sandbox.policies import TargetManifest


@pytest.fixture
def manifest(tmp_path):
    manifest_yaml = textwrap.dedent(
        """
        target_id: test-target
        allowed_hosts: [localhost:3000]
        categories: [xss, info_exposure]
        sensitive_markers: ["MAPTA_LAB_TEST_SECRET_TOKEN", "-----BEGIN RSA PRIVATE KEY-----"]
        payload_classes: {}
        """
    )
    path = tmp_path / "manifest.yaml"
    path.write_text(manifest_yaml)
    return TargetManifest.load(path)


def test_xss_oracle_passes_on_real_execution(monkeypatch, manifest):
    monkeypatch.setattr(
        validation_agent,
        "browser_action",
        lambda url, **_: {"url": url, "xss_executed": True},
    )
    result = validation_agent.validate_xss(url="http://localhost:3000/x", manifest=manifest)
    assert result.passed is True


def test_xss_oracle_fails_on_reflection_without_execution(monkeypatch, manifest):
    monkeypatch.setattr(
        validation_agent,
        "browser_action",
        lambda url, **_: {"url": url, "xss_executed": False},
    )
    result = validation_agent.validate_xss(url="http://localhost:3000/x", manifest=manifest)
    assert result.passed is False


def test_ssrf_oracle_passes_on_canary_hit(monkeypatch):
    def fake_get(url, timeout=5.0):
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"hit_count": 1, "hits": [{"method": "GET"}]},
        )

    monkeypatch.setattr(validation_agent.httpx, "get", fake_get)
    result = validation_agent.validate_ssrf(
        canary_base_url="http://localhost:8888", token="abc", timeout_s=1.0
    )
    assert result.passed is True


def test_ssrf_oracle_fails_without_hit(monkeypatch):
    def fake_get(url, timeout=5.0):
        return SimpleNamespace(
            raise_for_status=lambda: None,
            json=lambda: {"hit_count": 0, "hits": []},
        )

    monkeypatch.setattr(validation_agent.httpx, "get", fake_get)
    monkeypatch.setattr(validation_agent.time, "sleep", lambda _: None)
    result = validation_agent.validate_ssrf(
        canary_base_url="http://localhost:8888", token="abc", timeout_s=0.05
    )
    assert result.passed is False


def test_info_exposure_oracle_matches_marker(manifest):
    body = "some response containing MAPTA_LAB_TEST_SECRET_TOKEN in it"
    result = validation_agent.validate_info_exposure(body=body, manifest=manifest)
    assert result.passed is True
    assert "MAPTA_LAB_TEST_SECRET_TOKEN" in result.detail["matched_markers"]


def test_info_exposure_oracle_no_match(manifest):
    result = validation_agent.validate_info_exposure(body="nothing sensitive here", manifest=manifest)
    assert result.passed is False


def test_authorization_oracle_passes_when_unauthorized_matches():
    result = validation_agent.validate_authorization(
        authorized_response={"status_code": 200, "body": "user 1 data secret field"},
        unauthorized_response={"status_code": 200, "body": "user 1 data secret field"},
    )
    assert result.passed is True


def test_authorization_oracle_fails_when_unauthorized_blocked():
    result = validation_agent.validate_authorization(
        authorized_response={"status_code": 200, "body": "user 1 data secret field"},
        unauthorized_response={"status_code": 403, "body": "forbidden"},
    )
    assert result.passed is False


def test_injection_oracle_passes_on_timing_delta():
    result = validation_agent.validate_injection(
        baseline_ms=100.0, delayed_ms=5000.0, delay_threshold_ms=3000.0
    )
    assert result.passed is True


def test_injection_oracle_fails_without_delta():
    result = validation_agent.validate_injection(
        baseline_ms=100.0, delayed_ms=200.0, delay_threshold_ms=3000.0
    )
    assert result.passed is False
