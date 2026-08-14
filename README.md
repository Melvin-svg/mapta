# MAPTA-Lab

Multi-Agent Autonomous Web Security Assessment & CTF Solver — a small,
reproducible, research-oriented system inspired by the MAPTA paper. Full
design rationale lives in `../MAPTA_Lab_Project_Thoughts_and_Planning_reviewed.md`.

This repository implements the **core evidence-gated assessment loop**
(reviewed plan §24, Phases 0-5) against OWASP Juice Shop, using the Anthropic
API as the Coordinator's LLM backend:

```
TARGET → COORDINATOR → TEST → OBSERVATION → EVIDENCE → VALIDATOR → PASS/FAIL
```

No LLM output is ever treated as a finding by itself — every candidate is
gated behind a concrete, machine-checkable validation oracle
(`agents/validation/agent.py`).

## What's built

| Piece | Where |
|---|---|
| Tool registry + per-call policy enforcement (target allowlist, payload-class allowlist, rate limit) | `tools/registry.py`, `sandbox/policies.py` |
| Sandbox lifecycle (Docker Compose per assessment) | `sandbox/manager.py`, `sandbox/docker.py` |
| Explicit state machine + budget/early-stop tracking | `coordinator/state.py` |
| Coordinator (Claude tool-use loop) | `coordinator/agent.py`, `coordinator/planner.py` |
| Recon Agent (deterministic initial sweep) | `agents/recon/agent.py` |
| Web Agent (executes Coordinator-directed tests) | `agents/web/agent.py` |
| Validation Agent — per-category oracles (XSS, SSRF, injection, authorization, info exposure, misconfiguration) | `agents/validation/agent.py` |
| Evidence store (flat schema per §8) | `storage/` |
| Minimal API (`POST /assessments`, `GET /assessments/{id}`) | `api/` |
| Canary/OOB-callback service for SSRF + blind-injection oracles | `targets/juice-shop/canary/` |

## What's explicitly deferred

Per the plan's own build order (§24: "do not start with the dashboard,
dozens of tools, or a complex agent framework"), this pass stops before:

- **Source Agent / white-box mode** (§6.3, §12) — black-box CTF loop first
- **Dashboard / UI** (§7 phase, Streamlit or React) — API-only for now
- **Multi-agent delegation refinements** beyond a single Coordinator driving
  Recon + Web + Validation sequentially
- **Typed-edge Evidence Graph** (§8, reviewed-plan Gap 3) — the current
  schema is the flat `evidence: [id, id, ...]` shape from §8's original
  example, not yet the branch-on-retry graph structure the review
  recommends before claiming reproducibility as a contribution
- **Benchmark + research experiments** (§16, Phase 9)

These are Phase 6+ work and are called out here so the flat evidence schema
and single-agent driver aren't mistaken for the finished design.

## Setup

```bash
cp .env.example .env   # fill in ANTHROPIC_API_KEY
python -m venv .venv && source .venv/Scripts/activate  # Windows Git Bash
pip install -e ".[dev]"
playwright install --with-deps chromium
```

Bring up the target + canary containers:

```bash
docker compose up -d juice-shop canary
```

Run the API:

```bash
uvicorn api.main:app --reload
```

Start an assessment:

```bash
curl -X POST http://localhost:8000/assessments -H "Content-Type: application/json" -d '{"target_id": "juice-shop"}'
curl http://localhost:8000/assessments/<job_id>
```

## Tests

```bash
pytest tests/ -q
```

Covers tool-registry policy enforcement (allowlist rejection, payload-class
rejection, rate limiting), state-machine transitions and budget/early-stop
behavior (max tool calls, repeated-strategy detection, no-progress
detection, retry budget), and each validation oracle in isolation.

## Design gaps this build resolves

The reviewed plan (§25.2) flagged 6 design gaps to close before Phases 4-6.
This build addresses the ones relevant to Phases 0-5 concretely rather than
leaving them as diagram boxes:

- **Gap 1** (controlled-test enforcement): every tool call — not just once
  per job — re-checks the target allowlist and, for state-changing tests,
  a per-category payload-class allowlist. See `sandbox/policies.py`.
- **Gap 2** (validation oracle for non-CTF targets): each v1 category has a
  concrete PASS signal — DOM script execution for XSS, OOB canary callback
  for SSRF, OOB or timing differential for injection, response-diff for
  authorization, pre-registered marker match for info exposure. See
  `agents/validation/agent.py`.
- **Gap 4** (no-progress / repeated-strategy detection): a strategy
  signature is `sha256(tool + target + payload_class)`; "no progress" is
  measured against actual evidence-store growth, not step count alone. See
  `coordinator/state.py`.
- **Gap 6** (shared-state boundary): agents write only structured
  `Observation`/`Evidence` records to the shared store; the Coordinator
  reads those back via the `evidence_query` tool rather than seeing raw
  tool transcripts. See `tools/evidence.py`.

Gaps 3 (typed evidence-graph edges) and 5 (Report Generator design) are
scoped to Phase 6+ and intentionally not addressed here.
