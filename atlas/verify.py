"""Copy-paste verification checklist, runnable without a model API key."""
from __future__ import annotations

import sys
from pathlib import Path
from types import SimpleNamespace

from atlas.config import CONFIG
from atlas.corpus.handle import CorpusHandle
from atlas.corpus.store import Store
from atlas.demo.seed import load_truth, seed
from atlas.evidence.ledger import CoverageLedger
from atlas.router.classifier import classify
from atlas.router.gate import run_gate
from atlas.router.router import TaskRouter
from atlas.rlm.budgets import Budget
from atlas.rlm.engine import RLMEngine
from atlas.rlm.prompts import SYSTEM_PROMPT
from atlas.sandbox.subprocess_backend import SubprocessSandbox
from atlas.service import AtlasService
from atlas.util import sha256

RESULTS: list[tuple[str, bool, str]] = []


def check(name: str, fn) -> None:
    try:
        ok, detail = fn()
    except Exception as exc:  # noqa: BLE001
        ok, detail = False, f"{type(exc).__name__}: {exc}"
    RESULTS.append((name, ok, detail))
    print(f"[{'PASS' if ok else 'FAIL'}] {name}: {detail}")


def verify_all() -> int:
    CONFIG.ensure_dirs()
    if not Path(CONFIG.db_path).exists():
        seed(CONFIG.db_path, "data/ground_truth.json", reset=True)
    store = Store(CONFIG.db_path)
    truth = load_truth("data/ground_truth.json")
    service = AtlasService(store)
    tasks = {t["task_id"]: t for t in truth["tasks"]}
    engine = RLMEngine(store, CONFIG)

    legal_only = next((d for d in store.all_documents()
                       if d.status == "active" and d.acl == ["legal"]), None)

    def acl_direct():
        assert legal_only, "no legal-only document in corpus"
        handle = CorpusHandle(store, "bob", "verify_acl", {}, CoverageLedger({}))
        out = handle.read(legal_only.doc_id)
        assert out.get("error"), "bob read a legal-only document"
        assert not any(d["doc_id"] == legal_only.doc_id for d in handle.manifest())
        assert handle.outline(legal_only.doc_id) == []
        assert handle.grep("indemnification", scope={"doc_ids": [legal_only.doc_id]}) == []
        audits = store.audit_rows("verify_acl")
        assert audits and any(a["allowed"] == 0 for a in audits), "denied access not audited"
        return True, f"bob denied {legal_only.doc_id}; {len(audits)} audit rows"

    def acl_retrieval():
        hits = service.retriever.search("indemnification cap", "bob", k=30)
        bad = [h.doc_id for h in hits if not store.can_access("bob", store.get(h.doc_id, h.version))]
        assert not bad, f"leaked: {bad[:3]}"
        admin = service.retriever.search("indemnification cap", "admin", k=20)
        leak = 0
        for h in admin:
            doc = store.get(h.doc_id, h.version)
            if doc and "procurement" not in doc.acl and "legal" not in doc.acl:
                leak += 1
        return True, f"pre-filter leaks=0; late-filter would expose {leak}/20 passages"

    def sandbox_limits():
        sbx = SubprocessSandbox(str(Path(CONFIG.runs_dir) / "verify_sbx"),
                                lambda op, payload: None, CONFIG.max_output_chars)
        sbx.start()
        try:
            assert "policy" in sbx.execute("import os").error
            assert "policy" in sbx.execute("open('/etc/passwd')").error
            # Run the output test before the timeout test: a timeout kills the
            # session, so a later call would fail with "not running" instead.
            out = sbx.execute("print('x'*50000)")
            assert len(out.stdout) == CONFIG.max_output_chars
            assert set(out.stdout) == {"x"}
            assert sbx.execute("while True:\n    pass", timeout=0.5).timed_out
        finally:
            sbx.close()
        return True, "imports/open blocked; timeout enforced; output capped"

    def budget_cap():
        task = tasks["D5"]
        budget = Budget(max_iterations=4, max_sub_calls=8, max_usd=0.0, wall_clock_s=30)
        result = engine.run(task, "auditor", scope=task["scope"], budget=budget)
        assert result.status == "partial", result.status
        assert result.budget["stopped_reason"] == "max_usd"
        assert "max_usd" in result.answer.get("notes", "")
        return True, "zero-dollar budget stops with an explicit partial result"

    def router():
        router = TaskRouter(store, CONFIG)
        lookup = router.decide("What termination notice does CON-0042 require?", corpus_docs=200)
        audit = router.decide("List every contract missing a termination clause", corpus_docs=200)
        assert lookup.route == "rag", lookup.route
        gate = router.gate_status()
        assert audit.route == ("rlm" if gate["passed"] else "rag"), audit.route
        assert classify("How many errors did service alpha log?")["kind"] != "lookup"
        return True, f"lookup->rag; exhaustive->{audit.route}; gate={gate['passed']}"

    def gate_block():
        def weak(task):
            return SimpleNamespace(answer={"content": "", "findings": {}}, status="partial")
        report = run_gate(store, truth, CONFIG, rlm_runner=weak, persist=False)
        assert not report.passed
        return True, f"weak model blocked ({report.rlm_score:.2f} vs {report.baseline_score:.2f})"

    def coverage():
        task = tasks["D5"]
        result = engine.run(task, "auditor", scope=task["scope"], budget=Budget(max_usd=0.5))
        assert result.coverage["examined_docs"] >= 1
        assert result.evidence["total"] >= 1
        assert result.evidence["support_rate"] == 1.0
        assert result.answer["content"]
        return True, (f"{result.coverage['examined_docs']}/{result.coverage['manifest_docs']} docs; "
                      f"{result.evidence['total']} claims, support={result.evidence['support_rate']}")

    def audit_trail():
        rows = store.audit_rows(limit=5)
        assert rows
        return True, f"{len(rows)} recent audit rows"

    check("ACL isolation (direct handle)", acl_direct)
    check("ACL isolation (retrieval pre-filter)", acl_retrieval)
    check("Sandbox escape and limits", sandbox_limits)
    check("Budget hard stop", budget_cap)
    check("Router decision", router)
    check("Capability gate blocks a weak model", gate_block)
    check("Coverage ledger and evidence", coverage)
    check("Audit trail", audit_trail)

    failed = [r for r in RESULTS if not r[1]]
    print(f"\n{len(RESULTS) - len(failed)}/{len(RESULTS)} checks passed")
    if failed:
        print("FAILED: " + ", ".join(r[0] for r in failed))
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(verify_all())
