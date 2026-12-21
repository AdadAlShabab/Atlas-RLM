"""Create the configured sandbox. Refuses in-process execution in production."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Any, Callable

from atlas.config import CONFIG, Config
from atlas.sandbox.base import SandboxSession
from atlas.sandbox.docker_backend import DockerSandbox
from atlas.sandbox.subprocess_backend import SubprocessSandbox


def create_sandbox(config: Config, workdir: str, handler: Callable[[str, dict[str, Any]], Any],
                   backend: str | None = None) -> SandboxSession:
    backend = (backend or config.sandbox_backend).lower()
    if backend == "docker":
        if not DockerSandbox.available():
            raise RuntimeError("Docker sandbox requested but Docker is not available")
        host_workdir = None
        if config.sandbox_host_runs_dir:
            try:
                rel = Path(workdir).resolve().relative_to(Path(config.runs_dir).resolve())
            except ValueError as exc:
                raise RuntimeError("sandbox workdir is outside ATLAS_RUNS_DIR; "
                                   "check ATLAS_RUNS_DIR and ATLAS_SANDBOX_HOST_RUNS_DIR") from exc
            host_workdir = str(Path(config.sandbox_host_runs_dir) / rel)
        return DockerSandbox(workdir, handler, image=config.sandbox_image,
                             max_output_chars=config.max_output_chars,
                             host_workdir=host_workdir)
    if backend in {"subprocess", "local"}:
        if os.getenv("ATLAS_ENV", "dev") == "production":
            raise RuntimeError("subprocess sandbox is not allowed when ATLAS_ENV=production; "
                               "set ATLAS_SANDBOX_BACKEND=docker")
        return SubprocessSandbox(workdir, handler, config.max_output_chars)
    raise ValueError(f"unknown sandbox backend: {backend}")


def run_workdir(runs_dir: str, run_id: str) -> str:
    path = Path(runs_dir) / run_id / "sandbox"
    path.mkdir(parents=True, exist_ok=True)
    return str(path)
