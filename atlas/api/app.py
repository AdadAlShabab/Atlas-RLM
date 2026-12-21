"""FastAPI application and static UI."""
from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, Field

from atlas.config import CONFIG, Config
from atlas.corpus.store import Store
from atlas.demo.seed import load_truth
from atlas.router.gate import run_gate
from atlas.service import AtlasService
from atlas.util import json_loads, now_iso
from atlas.api.jobs import JobManager


class AskRequest(BaseModel):
    question: str = Field(min_length=3, max_length=8000)
    user: str = "auditor"
    kind: str | None = None
    scope: dict[str, Any] | None = None
    params: dict[str, Any] | None = None
    force_route: str | None = None
    budget_usd: float | None = None
    approved: bool = True
    high_stakes: bool = False
    webhook_url: str | None = None
    webhook_secret: str | None = None


class EstimateRequest(BaseModel):
    question: str = Field(min_length=3, max_length=8000)
    kind: str | None = None


def create_app(config: Config = CONFIG, store: Store | None = None,
               service: AtlasService | None = None, seed_if_missing: bool = True) -> FastAPI:
    app = FastAPI(title="Atlas-RLM", version="0.1.0")
    config.ensure_dirs()
    seeded_now = False
    if store is None:
        if seed_if_missing and not Path(config.db_path).exists():
            from atlas.demo.seed import seed as seed_corpus
            seed(config.db_path, str(Path("data/ground_truth.json")))
            seeded_now = True
        store = Store(config.db_path)
    svc = service or AtlasService(store, config)
    jobs = JobManager(store, svc, config)

    app.state.store = store
    app.state.service = svc
    app.state.config = config
    app.state.jobs = jobs

    def get_user(x_user: str = Header(default="auditor"),
                 authorization: str | None = Header(default=None)) -> str:
        mode = os.getenv("ATLAS_AUTH_MODE", "dev")
        if mode == "dev":
            return x_user
        if not authorization or not authorization.startswith("Bearer "):
            raise HTTPException(401, "OIDC bearer token required")
        # Production: validate the JWT with the IdP's JWKS here. See docs/04-security.md.
        raise HTTPException(501, "OIDC validation is not configured; set ATLAS_AUTH_MODE=dev for the demo")

    @app.on_event("startup")
    def startup() -> None:
        if config.sandbox_host_runs_dir and not Path(config.sandbox_host_runs_dir).is_absolute():
            raise RuntimeError("ATLAS_SANDBOX_HOST_RUNS_DIR must be an absolute host path")
        if (config.sandbox_backend == "docker" and Path("/.dockerenv").exists()
                and not config.sandbox_host_runs_dir):
            raise RuntimeError(
                "containerized API with the Docker sandbox needs "
                "ATLAS_SANDBOX_HOST_RUNS_DIR (the host path mounted at ATLAS_RUNS_DIR). "
                "See docker-compose.yml.")
        if config.sandbox_backend == "docker":
            from atlas.sandbox.docker_backend import DockerSandbox
            if not DockerSandbox.available():
                raise RuntimeError("Docker sandbox backend is selected but no Docker API answers; "
                                   "start the proxy or set ATLAS_SANDBOX_BACKEND=subprocess for dev")
        truth_path = Path("data/ground_truth.json")
        # Run the gate once, on first seed. Later starts reuse the persisted result.
        if seeded_now and config.model_backend == "mock" and truth_path.exists():
            try:
                run_gate(store, load_truth(str(truth_path)), config)
            except Exception as exc:  # noqa: BLE001
                print(f"[startup] gate failed to run: {exc}")

    @app.get("/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "time": now_iso(), "db": store.count(),
                "backend": config.model_backend, "sandbox": config.sandbox_backend}

    @app.get("/api/meta")
    def meta() -> dict[str, Any]:
        from atlas.rlm.prompts import SYSTEM_PROMPT
        from atlas.util import sha256
        gate = store.get_gate(config.root_model, sha256(SYSTEM_PROMPT)[:12])
        truth_path = Path("data/ground_truth.json")
        demo = json_loads(truth_path.read_text(encoding="utf-8"), {}) if truth_path.exists() else {}
        return {
            "models": {"root": config.root_model, "sub": config.sub_model,
                       "backend": config.model_backend, "mock": config.model_backend != "openai"},
            "sandbox": config.sandbox_backend,
            "limits": {"max_iterations": config.max_iterations, "max_sub_calls": config.max_sub_calls,
                       "max_depth": config.max_depth, "wall_clock_s": config.wall_clock_s,
                       "default_budget_usd": config.default_budget_usd},
            "gate": gate,
            "demo_tasks": [{k: t.get(k) for k in ("task_id", "kind", "question", "scope", "params")}
                           for t in demo.get("tasks", [])],
            "counts": store.count(),
        }

    @app.post("/api/estimate")
    def estimate(req: EstimateRequest) -> dict[str, Any]:
        return svc.estimate(req.question, kind=req.kind)

    @app.post("/api/ask")
    def ask(req: AskRequest, user: str = Depends(get_user)) -> dict[str, Any]:
        uid = user if user != "auditor" else req.user
        return svc.ask(req.question, uid, kind=req.kind, scope=req.scope, params=req.params,
                       force_route=req.force_route, budget_usd=req.budget_usd,
                       approved=req.approved, high_stakes=req.high_stakes)

    @app.post("/api/jobs")
    def submit(req: AskRequest, user: str = Depends(get_user)) -> dict[str, Any]:
        uid = user if user != "auditor" else req.user
        payload = req.model_dump()
        payload["user"] = uid
        job_id = jobs.submit(payload)
        return {"job_id": job_id, "status": "queued"}

    @app.get("/api/jobs/{job_id}")
    def job(job_id: str) -> dict[str, Any]:
        data = store.get_job(job_id)
        if not data:
            raise HTTPException(404, "job not found")
        return data

    @app.get("/api/jobs/{job_id}/events")
    def job_events(job_id: str) -> StreamingResponse:
        if not store.get_job(job_id):
            raise HTTPException(404, "job not found")
        path = jobs.events_path(job_id)

        def stream():
            sent = 0
            import time
            deadline = time.time() + 900
            while time.time() < deadline:
                if path.exists():
                    lines = path.read_text(encoding="utf-8").splitlines()
                    while sent < len(lines):
                        yield f"data: {lines[sent]}\n\n"
                        sent += 1
                data = store.get_job(job_id)
                if data and data["status"] in {"completed", "failed", "cancelled"}:
                    yield f"data: {json.dumps({'type': 'job_end', 'status': data['status']})}\n\n"
                    return
                time.sleep(0.4)
        return StreamingResponse(stream(), media_type="text/event-stream")

    @app.post("/api/jobs/{job_id}/cancel")
    def cancel(job_id: str) -> dict[str, Any]:
        if not store.get_job(job_id):
            raise HTTPException(404, "job not found")
        return {"cancelled": jobs.cancel(job_id)}

    @app.get("/api/runs")
    def runs(limit: int = 30) -> list[dict[str, Any]]:
        root = Path(config.runs_dir)
        items = []
        if root.exists():
            for d in sorted((p for p in root.iterdir() if p.is_dir()),
                            key=lambda p: p.stat().st_mtime, reverse=True)[:limit]:
                f = d / "run.json"
                if not f.exists():
                    continue
                try:
                    data = json.loads(f.read_text(encoding="utf-8"))
                except (OSError, json.JSONDecodeError):
                    continue
                items.append({"run_id": data.get("run_id"), "kind": data.get("kind"),
                              "route": data.get("route"), "status": data.get("status"),
                              "question": data.get("question", "")[:160],
                              "cost_usd": data.get("budget", {}).get("cost_usd"),
                              "docs": data.get("coverage", {}).get("examined_docs"),
                              "claims": data.get("evidence", {}).get("total"),
                              "started": data.get("started")})
        return items

    @app.get("/api/runs/{run_id}")
    def run_detail(run_id: str) -> dict[str, Any]:
        f = Path(config.runs_dir) / run_id / "run.json"
        if not f.exists():
            raise HTTPException(404, "run not found")
        return json.loads(f.read_text(encoding="utf-8"))

    @app.get("/api/runs/{run_id}/diff/{other}")
    def run_diff(run_id: str, other: str) -> dict[str, Any]:
        a = Path(config.runs_dir) / run_id / "run.json"
        b = Path(config.runs_dir) / other / "run.json"
        if not a.exists() or not b.exists():
            raise HTTPException(404, "run not found")
        da = json.loads(a.read_text(encoding="utf-8"))
        db = json.loads(b.read_text(encoding="utf-8"))
        return {
            "a": {"run_id": run_id, "model": da.get("model"), "status": da.get("status"),
                  "answer": da.get("answer", {}).get("content", "")[:2000],
                  "cost_usd": da.get("budget", {}).get("cost_usd"),
                  "steps": len(da.get("trajectory", [])),
                  "coverage": da.get("coverage", {}).get("doc_coverage")},
            "b": {"run_id": other, "model": db.get("model"), "status": db.get("status"),
                  "answer": db.get("answer", {}).get("content", "")[:2000],
                  "cost_usd": db.get("budget", {}).get("cost_usd"),
                  "steps": len(db.get("trajectory", [])),
                  "coverage": db.get("coverage", {}).get("doc_coverage")},
            "same_answer": da.get("answer", {}).get("content") == db.get("answer", {}).get("content"),
        }

    @app.get("/api/audit")
    def audit(run_id: str | None = None, limit: int = 100) -> list[dict[str, Any]]:
        return store.audit_rows(run_id=run_id, limit=min(limit, 500))

    @app.get("/metrics")
    def metrics() -> Any:
        """Prometheus text format. Optional: scrape this endpoint or use OTel."""
        counts = store.count()
        rows = store.audit_rows(limit=10000)
        allowed = sum(1 for r in rows if r["allowed"] == 1)
        denied = sum(1 for r in rows if r["allowed"] == 0)
        body = (
            f"atlas_documents_total {counts['documents']}\n"
            f"atlas_documents_active {counts['active']}\n"
            f"atlas_corpus_chars {counts['chars']}\n"
            f"atlas_audit_allowed_total {allowed}\n"
            f"atlas_audit_denied_total {denied}\n"
        )
        from fastapi.responses import PlainTextResponse
        return PlainTextResponse(body, media_type="text/plain; version=0.0.4")

    @app.get("/api/demo")
    def demo() -> dict[str, Any]:
        truth_path = Path("data/ground_truth.json")
        if not truth_path.exists():
            raise HTTPException(404, "demo truth not found; run python -m atlas.cli demo")
        return json.loads(truth_path.read_text(encoding="utf-8"))

    index = Path(config.web_dir) / "index.html"

    @app.get("/")
    def ui() -> FileResponse:
        if not index.exists():
            raise HTTPException(404, "UI not installed")
        return FileResponse(index)

    @app.exception_handler(Exception)
    def unhandled(request: Request, exc: Exception) -> JSONResponse:
        return JSONResponse(status_code=500, content={"error": f"{type(exc).__name__}: {exc}"})

    return app


app = create_app()
