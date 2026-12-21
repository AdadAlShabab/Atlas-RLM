"""Background jobs: submit -> status/SSE -> result, with cancellation and webhook."""
from __future__ import annotations

import hashlib
import hmac
import json
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any, Callable

import httpx

from atlas.config import CONFIG, Config
from atlas.corpus.store import Store
from atlas.service import AtlasService
from atlas.util import new_id, now_iso


class JobManager:
    def __init__(self, store: Store, service: AtlasService, config: Config = CONFIG,
                 workers: int = 2):
        self.store = store
        self.service = service
        self.config = config
        self.executor = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="atlas-job")
        self.events_dir = Path(config.runs_dir) / "jobs"
        self.events_dir.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()

    def submit(self, request: dict[str, Any]) -> str:
        job_id = new_id("job")
        self.store.save_job(job_id, request.get("user", "auditor"), "queued", request)
        self.executor.submit(self._run, job_id, request)
        return job_id

    def events_path(self, job_id: str) -> Path:
        return self.events_dir / f"{job_id}.jsonl"

    def _emit(self, job_id: str, event: dict[str, Any]) -> None:
        event.setdefault("ts", now_iso())
        with self._lock:
            with self.events_path(job_id).open("a", encoding="utf-8") as f:
                f.write(json.dumps(event, default=str) + "\n")

    def _run(self, job_id: str, request: dict[str, Any]) -> None:
        job = self.store.get_job(job_id)
        if not job or job.get("cancel"):
            self.store.save_job(job_id, request.get("user", "auditor"), "cancelled", request)
            return
        self.store.save_job(job_id, request["user"], "running", request)
        self._emit(job_id, {"type": "job_start", "question": request.get("question", "")})
        try:
            result = self.service.ask(
                request["question"], request["user"],
                kind=request.get("kind"), scope=request.get("scope"),
                params=request.get("params"), force_route=request.get("force_route"),
                budget_usd=request.get("budget_usd"), approved=request.get("approved", True),
                high_stakes=request.get("high_stakes", False),
                on_event=lambda ev: self._emit(job_id, ev))
            self._emit(job_id, {"type": "job_result", "status": result.get("status"),
                                "route": result.get("route")})
            self.store.save_job(job_id, request["user"], "completed", request, result=result)
            self._webhook(request, job_id, result)
        except Exception as exc:  # noqa: BLE001 - recorded for the client
            self._emit(job_id, {"type": "job_error", "error": f"{type(exc).__name__}: {exc}"})
            self.store.save_job(job_id, request["user"], "failed", request,
                                error=f"{type(exc).__name__}: {exc}")

    def _webhook(self, request: dict[str, Any], job_id: str, result: dict[str, Any]) -> None:
        url = request.get("webhook_url")
        if not url:
            return
        body = json.dumps({"job_id": job_id, "status": result.get("status"),
                           "route": result.get("route"), "result": result}, default=str).encode()
        headers = {"Content-Type": "application/json"}
        secret = request.get("webhook_secret") or ""
        if secret:
            headers["X-Atlas-Signature"] = hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()
        try:
            httpx.post(url, content=body, headers=headers, timeout=10)
        except Exception:
            pass

    def cancel(self, job_id: str) -> bool:
        job = self.store.get_job(job_id)
        if not job:
            return False
        self.store.conn.execute("UPDATE jobs SET cancel=1 WHERE job_id=?", (job_id,))
        self.store.conn.commit()
        if job["status"] == "queued":
            self.store.save_job(job_id, job["user_id"], "cancelled", job["request"])
        else:
            self._emit(job_id, {"type": "cancel_requested",
                                "note": "the run stops at its next budget check"})
        return True
