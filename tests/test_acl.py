from atlas.corpus.handle import CorpusHandle
from atlas.evidence.ledger import CoverageLedger


def test_bob_cannot_read_legal_only_document(env):
    store = env["store"]
    handle = CorpusHandle(store, "bob", "run_acl", {}, CoverageLedger({}))
    legal_only = next(d for d in store.all_documents() if d.status == "active" and d.acl == ["legal"])
    assert store.can_access("bob", legal_only) is False
    assert handle.read(legal_only.doc_id).get("error")
    assert handle.read_slice(legal_only.doc_id, 0, 200).get("error")
    assert handle.outline(legal_only.doc_id) == []
    assert handle.stat(legal_only.doc_id) is None
    assert handle.grep(legal_only.doc_id, scope={"doc_ids": [legal_only.doc_id]}) == []
    assert legal_only.doc_id not in {d["doc_id"] for d in handle.manifest()}
    assert any(r["allowed"] == 0 for r in store.audit_rows("run_acl")), "denial must be audited"


def test_admin_can_read(env):
    store = env["store"]
    handle = CorpusHandle(store, "admin", "run_admin", {}, CoverageLedger({}))
    legal_only = next(d for d in store.all_documents() if d.status == "active" and d.acl == ["legal"])
    out = handle.read(legal_only.doc_id)
    assert "text" in out and out["text"]
    hits = handle.grep(legal_only.doc_id, scope={"doc_ids": [legal_only.doc_id]})
    assert hits and hits[0]["doc_id"] == legal_only.doc_id


def test_retriever_never_returns_unentitled_documents(env):
    store, retriever = env["store"], env["retriever"]
    legal_only = next(d for d in store.all_documents() if d.status == "active" and d.acl == ["legal"])
    hits = retriever.search(legal_only.title + " indemnification", "bob", k=30)
    assert hits
    assert legal_only.doc_id not in {h.doc_id for h in hits}
    for h in hits:
        doc = store.get(h.doc_id, h.version)
        assert store.can_access("bob", doc), f"leak: {h.doc_id}"
