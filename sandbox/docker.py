"""Thin wrapper around `docker compose` for per-job ephemeral stacks.

Each assessment gets its own Compose project (unique --project-name) so
containers, networks, and volumes don't collide across concurrent jobs, and
so `down` cleanly tears down exactly that job's resources (§5 lifecycle:
CREATE → ... → DESTROY).
"""
from __future__ import annotations

import subprocess
from pathlib import Path

COMPOSE_FILE = Path(__file__).resolve().parent.parent / "docker-compose.yml"


class DockerSandboxStack:
    def __init__(self, project_name: str, compose_file: Path = COMPOSE_FILE) -> None:
        self.project_name = project_name
        self.compose_file = compose_file

    def _run(self, *args: str) -> subprocess.CompletedProcess:
        cmd = [
            "docker",
            "compose",
            "-f",
            str(self.compose_file),
            "-p",
            self.project_name,
            *args,
        ]
        return subprocess.run(cmd, capture_output=True, text=True, check=True)

    def up(self) -> None:
        self._run("up", "-d", "juice-shop", "canary")

    def down(self) -> None:
        self._run("down", "-v")

    def logs(self, service: str) -> str:
        result = self._run("logs", service)
        return result.stdout
