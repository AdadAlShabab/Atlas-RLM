import json
import time

from fastapi.testclient import TestClient

from atlas.api.app import create_app
from atlas.service import AtlasService


def test_api_endpoints(env):
    app = create_app(env["config"], store=env["store"],
                     service=AtlasService(env["store"], env["config"], env["retriever"]),
                     seed_if_missing=False)
    with TestClient(app) as c:
        assert c.get("/health").json()["status"] == "ok"
        meta = c.get("/api/meta").json()
        assert "gate" in meta and meta["counts"]["documents"] > 0
        est = c.post("/api/estimate", json={"question": "How many errors are in the logs?"})
        assert est.status_code == 200 and "estimate" in est.json()
        ask = c.post("/api/ask", json={"question": "What termination notice does CON-0002 require?",
                                       "user": "auditor", "kind": "lookup", "force_route": "rag"})
        assert ask.status_code == 200
        assert ask.json()["route"] == "rag"
        assert ask.json()["answer"]["content"]

        # A user without the legal group must not see a legal-only document.
        legal_only = next(d for d in env["store"].all_documents()
                          if d.status == "active" and d.acl == ["legal"])
        denied = c.post("/api/ask", json={"question": legal_only.title,
                                          "user": "bob", "force_route": "rag"},
                        headers={"X-User": "bob"})
        assert denied.status_code == 200
        assert legal_only.doc_id not in json.dumps(denied.json()["answer"])

        job = c.post("/api/jobs", json={"question": "Count all error events.",
                                        "user": "auditor", "kind": "aggregation",
                                        "scope": {"sources": ["logs"]},
                                        "params": {"pattern": r"\[ERROR:[A-Z0-9_]+\]"},
                                        "force_route": "rag"})
        assert job.status_code == 200
        job_id = job.json()["job_id"]
        data = None
        for _ in range(60):
            data = c.get(f"/api/jobs/{job_id}").json()
            if data["status"] in {"completed", "failed", "cancelled"}:
                break
            time.sleep(0.1)
        assert data and data["status"] == "completed", data
        assert data["result"]["route"] == "rag"
        assert data["result"]["answer"]["content"]
        assert c.get("/").status_code == 200
