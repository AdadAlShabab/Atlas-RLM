"""Host-side mailbox server for sandbox RPC.

Files, not sockets: this works with `--network none`, on Windows, and inside
Docker without opening a port. Each request is authorized by the engine's
handler, which owns the CorpusHandle and the budget.
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path
from typing import Any, Callable


class MailboxServer:
    def __init__(self, workdir: str, handler: Callable[[str, dict[str, Any]], Any]):
        self.ipc = Path(workdir) / "ipc"
        self.req = self.ipc / "requests"
        self.res = self.ipc / "responses"
        self.req.mkdir(parents=True, exist_ok=True)
        self.res.mkdir(parents=True, exist_ok=True)
        self.handler = handler
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._loop, daemon=True, name="corpus-mailbox")
        self.errors: list[str] = []

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.is_set():
            try:
                files = sorted(self.req.glob("*.json"), key=lambda p: p.stat().st_mtime_ns)
            except OSError:
                files = []
            for path in files:
                if self._stop.is_set():
                    return
                data = None
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    time.sleep(0.01)
                    continue
                finally:
                    try:
                        path.unlink()
                    except OSError:
                        pass
                if data is None:
                    continue
                rid = str(data.get("id", "unknown"))
                try:
                    result = self.handler(data.get("op", ""), data.get("payload", {}) or {})
                    body = {"ok": True, "result": result}
                except Exception as exc:  # noqa: BLE001 - surface to sandbox
                    self.errors.append(f"{type(exc).__name__}: {exc}")
                    body = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
                final = self.res / (rid + ".json")
                done = self.res / (rid + ".json.done")
                final.write_text(json.dumps(body, default=str), encoding="utf-8")
                # The marker is written after the payload is closed, so the client
                # never reads a half-written file (a Windows-specific failure).
                done.write_text("1", encoding="utf-8")
            time.sleep(0.005)
