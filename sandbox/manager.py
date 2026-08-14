"""Job lifecycle manager (§5): CREATE → INITIALIZE → DEPLOY LOCAL TARGET →
RUN AGENTS → STORE ARTIFACTS → VALIDATE → GENERATE REPORT → DESTROY.

Each assessment gets its own directory (assessment-<id>/{workspace,artifacts,
evidence,logs,tmp}) and its own Docker Compose stack via sandbox/docker.py,
isolated on a network that only reaches the target and canary containers.
"""
from __future__ import annotations

import shutil
from dataclasses import dataclass
from pathlib import Path

from sandbox.docker import DockerSandboxStack
from sandbox.policies import TargetManifest

ASSESSMENTS_ROOT = Path("assessments")


@dataclass
class AssessmentPaths:
    root: Path
    workspace: Path
    artifacts: Path
    evidence: Path
    logs: Path
    tmp: Path

    @classmethod
    def create(cls, job_id: str) -> "AssessmentPaths":
        root = ASSESSMENTS_ROOT / f"assessment-{job_id}"
        paths = cls(
            root=root,
            workspace=root / "workspace",
            artifacts=root / "artifacts",
            evidence=root / "evidence",
            logs=root / "logs",
            tmp=root / "tmp",
        )
        for p in (paths.workspace, paths.artifacts, paths.evidence, paths.logs, paths.tmp):
            p.mkdir(parents=True, exist_ok=True)
        return paths

    def destroy(self) -> None:
        if self.root.exists():
            shutil.rmtree(self.root)


class SandboxManager:
    """Owns the per-job directory tree and Docker stack together."""

    def __init__(self, job_id: str, target_manifest_path: str | Path) -> None:
        self.job_id = job_id
        self.manifest = TargetManifest.load(target_manifest_path)
        self.paths: AssessmentPaths | None = None
        self.stack: DockerSandboxStack | None = None

    def initialize(self) -> None:
        self.paths = AssessmentPaths.create(self.job_id)

    def deploy_target(self) -> None:
        self.stack = DockerSandboxStack(project_name=f"assessment-{self.job_id}")
        self.stack.up()

    def teardown(self, *, keep_artifacts: bool = True) -> None:
        if self.stack is not None:
            self.stack.down()
        if self.paths is not None and not keep_artifacts:
            self.paths.destroy()
