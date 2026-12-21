"""Sandbox session interface."""
from __future__ import annotations

import abc
import queue
import threading
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from atlas.sandbox.mailbox import MailboxServer


@dataclass
class ExecResult:
    ok: bool
    stdout: str = ""
    error: str = ""
    answer: dict[str, Any] = field(default_factory=dict)
    timed_out: bool = False
    duration_ms: float = 0.0
    code: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {"ok": self.ok, "stdout": self.stdout, "error": self.error,
                "answer": self.answer, "timed_out": self.timed_out,
                "duration_ms": round(self.duration_ms, 2)}


class SandboxSession(abc.ABC):
    """A persistent Python REPL with a corpus/model mailbox."""

    name = "base"

    def __init__(self, workdir: str, handler: Callable[[str, dict[str, Any]], Any],
                 max_output_chars: int = 12000):
        self.workdir = str(Path(workdir).resolve())
        self.max_output_chars = max_output_chars
        self.mailbox = MailboxServer(self.workdir, handler)
        self._queue: queue.Queue[dict[str, Any]] = queue.Queue()
        self._reader: threading.Thread | None = None

    @abc.abstractmethod
    def start(self) -> None: ...

    @abc.abstractmethod
    def _send(self, msg: dict[str, Any]) -> None: ...

    @abc.abstractmethod
    def _stop_process(self) -> None: ...

    def _read_loop(self) -> None:
        raise NotImplementedError

    def execute(self, code: str, timeout: float = 20.0) -> ExecResult:
        from atlas.sandbox.policy import PolicyError, check_code
        import time

        start = time.perf_counter()
        try:
            check_code(code)
        except PolicyError as exc:
            return ExecResult(ok=False, error=f"policy: {exc}", code=code)
        try:
            self._send({"code": code})
            msg = self._queue.get(timeout=timeout)
        except queue.Empty:
            self._stop_process()
            return ExecResult(ok=False, error=f"timeout after {timeout}s", timed_out=True,
                              duration_ms=(time.perf_counter() - start) * 1000, code=code)
        except Exception as exc:  # broken pipe
            return ExecResult(ok=False, error=f"sandbox failure: {exc}",
                              duration_ms=(time.perf_counter() - start) * 1000, code=code)
        return ExecResult(ok=bool(msg.get("ok")), stdout=str(msg.get("stdout", ""))[:self.max_output_chars],
                          error=str(msg.get("error") or ""), answer=msg.get("answer") or {},
                          duration_ms=(time.perf_counter() - start) * 1000, code=code)

    def close(self) -> None:
        try:
            self._send({"op": "shutdown"})
        except Exception:
            pass
        self._stop_process()
        self.mailbox.stop()
