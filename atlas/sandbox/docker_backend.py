"""Hardened Docker sandbox: no network, read-only root, dropped capabilities."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Callable

from atlas.sandbox.base import SandboxSession

RUNNER = Path(__file__).with_name("runner.py")


class DockerSandbox(SandboxSession):
    name = "docker"

    def __init__(self, workdir: str, handler: Callable[[str, dict[str, Any]], Any],
                 image: str = "atlas-rlm/sandbox:0.1.0", max_output_chars: int = 12000,
                 memory: str = "512m", cpus: str = "0.5",
                 host_workdir: str | None = None):
        super().__init__(workdir, handler, max_output_chars)
        self.image = image
        self.memory = memory
        self.cpus = cpus
        # Docker-outside-of-Docker: the daemon resolves bind sources on the
        # host, not inside this API container. Callers set this to the host
        # path that is mounted at self.workdir.
        self.host_workdir = str(host_workdir or workdir)
        self.container_name = f"atlas-sbx-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._stderr_tail = ""

    @staticmethod
    def available() -> bool:
        try:
            r = subprocess.run(["docker", "info"], capture_output=True, timeout=8)
            return r.returncode == 0
        except Exception:
            return False

    def start(self) -> None:
        Path(self.workdir).mkdir(parents=True, exist_ok=True)
        shutil.copy2(RUNNER, Path(self.workdir) / "runner.py")
        cmd = [
            "docker", "run", "--rm", "-i",
            "--name", self.container_name,
            "--network", "none",
            "--read-only",
            "--tmpfs", "/tmp:rw,noexec,nosuid,size=64m",
            "--cap-drop", "ALL",
            "--security-opt", "no-new-privileges",
            "--pids-limit", "128",
            "--ulimit", "nofile=256:256",
            "--memory", self.memory,
            "--cpus", self.cpus,
        ]
        if os.name != "nt":
            # Match the API UID so the mounted mailbox is writable without root.
            cmd += ["--user", f"{os.getuid()}:{os.getgid()}"]
        cmd += [
            "-v", f"{self.host_workdir}:/work:rw",
            "-w", "/work",
            "-e", "ATLAS_WORKDIR=/work",
            "-e", f"ATLAS_MAX_OUTPUT={self.max_output_chars}",
            self.image,
            "python", "-I", "/work/runner.py",
        ]
        self.proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.PIPE, text=True, bufsize=1)
        self.mailbox.start()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._stderr_reader = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_reader.start()
        time.sleep(0.2)
        if self.proc.poll() is not None:
            detail = self._stderr_tail.strip()[-800:] or "docker exited"
            self._stop_process()
            self.mailbox.stop()
            raise RuntimeError(f"docker sandbox failed to start: {detail}")

    def _read_loop(self) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            try:
                self._queue.put(json.loads(line))
            except json.JSONDecodeError:
                self._queue.put({"ok": False, "error": f"bad sandbox frame: {line[:200]}"})
        self._queue.put({"ok": False, "error": "sandbox exited"})

    def _drain_stderr(self) -> None:
        # A full stderr pipe would block the container. Keep only the tail for
        # startup and crash diagnostics; never parse it as protocol.
        assert self.proc and self.proc.stderr
        for line in self.proc.stderr:
            self._stderr_tail = (self._stderr_tail + line)[-4000:]

    def _send(self, msg: dict[str, Any]) -> None:
        if not self.proc or self.proc.poll() is not None:
            raise RuntimeError("docker sandbox is not running")
        with self._lock:
            assert self.proc.stdin
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()

    def _stop_process(self) -> None:
        proc, name = self.proc, self.container_name
        self.proc = None
        if proc and proc.poll() is None:
            proc.kill()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        # Killing the docker client does not stop a running container.
        try:
            subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=8)
        except Exception:
            pass
