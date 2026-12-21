"""Subprocess backend: separate process, separate FS workspace, no network.

Limits: wall-clock and output are hard. CPU/memory limits use `resource` on
POSIX and are best-effort. This backend does NOT isolate the host filesystem or
network, so it is for development and CI. Production must use Docker or a
managed sandbox; see `atlas/sandbox/docker_backend.py`.
"""
from __future__ import annotations

import json
import os
import queue
import shutil
import subprocess
import sys
import threading
from pathlib import Path
from typing import Any, Callable

from atlas.sandbox.base import SandboxSession

RUNNER = Path(__file__).with_name("runner.py")


class SubprocessSandbox(SandboxSession):
    name = "subprocess-dev-only"

    def __init__(self, workdir: str, handler: Callable[[str, dict[str, Any]], Any],
                 max_output_chars: int = 12000):
        super().__init__(workdir, handler, max_output_chars)
        self.proc: subprocess.Popen | None = None
        self._lock = threading.Lock()
        self._stderr_tail = ""

    def start(self) -> None:
        Path(self.workdir).mkdir(parents=True, exist_ok=True)
        shutil.copy2(RUNNER, Path(self.workdir) / "runner.py")
        env = {
            "ATLAS_WORKDIR": self.workdir,
            "ATLAS_MAX_OUTPUT": str(self.max_output_chars),
            "PYTHONIOENCODING": "utf-8",
            "PATH": os.environ.get("PATH", ""),
            "PYTHONDONTWRITEBYTECODE": "1",
        }
        cmd = [sys.executable, "-I", str(Path(self.workdir) / "runner.py")]
        kwargs: dict[str, Any] = {}
        if os.name != "nt":
            kwargs["start_new_session"] = True
            try:
                import resource

                def limits() -> None:
                    resource.setrlimit(resource.RLIMIT_CPU, (30, 30))
                    resource.setrlimit(resource.RLIMIT_AS, (1 << 30, 1 << 30))
                    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
                    resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))

                kwargs["preexec_fn"] = limits
            except Exception:
                pass
        self.proc = subprocess.Popen(cmd, cwd=self.workdir, stdin=subprocess.PIPE,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     env=env, text=True, bufsize=1, **kwargs)
        self.mailbox.start()
        self._reader = threading.Thread(target=self._read_loop, daemon=True)
        self._reader.start()
        self._stderr_reader = threading.Thread(target=self._drain_stderr, daemon=True)
        self._stderr_reader.start()

    def _read_loop(self) -> None:
        assert self.proc and self.proc.stdout
        for line in self.proc.stdout:
            try:
                self._queue.put(json.loads(line))
            except json.JSONDecodeError:
                self._queue.put({"ok": False, "error": f"bad sandbox frame: {line[:200]}"})
        self._queue.put({"ok": False, "error": "sandbox exited"})

    def _drain_stderr(self) -> None:
        assert self.proc and self.proc.stderr
        for line in self.proc.stderr:
            self._stderr_tail = (self._stderr_tail + line)[-4000:]

    def _send(self, msg: dict[str, Any]) -> None:
        if not self.proc or self.proc.poll() is not None:
            raise RuntimeError("sandbox is not running")
        with self._lock:
            assert self.proc.stdin
            self.proc.stdin.write(json.dumps(msg) + "\n")
            self.proc.stdin.flush()

    def _stop_process(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
        self.proc = None
