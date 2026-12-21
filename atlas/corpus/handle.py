"""CorpusHandle: the only corpus surface a sandbox can reach.

Every call re-checks the CALLING user's entitlements at call time, so an index
that is stale, or a permission sync that lags, cannot leak a document through
this object. The handle never holds raw credentials and never exposes the
whole corpus as a single blob.
"""
from __future__ import annotations

import fnmatch
import re
from typing import Any

from atlas.corpus.index import grep_text
from atlas.corpus.store import Store
from atlas.evidence.ledger import CoverageLedger


class CorpusHandle:
    MAX_SLICE = 20000
    MAX_GREP_HITS = 200

    def __init__(self, store: Store, user_id: str, run_id: str,
                 scope: dict[str, Any] | None, ledger: CoverageLedger):
        self.store = store
        self.user_id = user_id
        self.run_id = run_id
        self.scope = scope or {}
        self.ledger = ledger

    # ---- scope + entitlement ---------------------------------------------
    def _in_scope(self, doc: Any, scope: dict[str, Any] | None = None) -> bool:
        sc = scope or self.scope
        doc_ids = sc.get("doc_ids")
        if doc_ids and doc.doc_id not in doc_ids:
            return False
        sources = sc.get("sources")
        if sources and doc.source not in sources:
            return False
        versions = sc.get("versions") or {}
        if versions and doc.doc_id in versions and versions[doc.doc_id] != doc.version:
            return False
        if not sc.get("include_superseded") and doc.status != "active":
            return False
        return True

    def _check(self, doc_id: str, version: str | None, action: str) -> Any | None:
        doc = self.store.get(doc_id, version)
        if doc is None:
            self.store.audit(self.user_id, self.run_id, action, f"{doc_id}:{version}", False, "not found")
            return None
        allowed = self.store.can_access(self.user_id, doc) and self._in_scope(doc)
        self.store.audit(self.user_id, self.run_id, action, f"{doc.doc_id}@{doc.version}",
                         allowed, f"acl={doc.acl}")
        return doc if allowed else None

    # ---- manifest / listing ----------------------------------------------
    def manifest(self) -> list[dict[str, Any]]:
        docs = self.store.all_documents(include_superseded=bool(self.scope.get("include_superseded")))
        out = []
        for doc in docs:
            if not self._in_scope(doc):
                continue
            if not self.store.can_access(self.user_id, doc):
                continue
            out.append(doc.summary())
        self.store.audit(self.user_id, self.run_id, "manifest", "scope", True, f"n={len(out)}")
        return out

    def list(self, scope: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        merged = dict(self.scope)
        scope = scope or {}
        for key in ("doc_ids", "sources", "include_superseded"):
            if key in scope:
                merged[key] = scope[key]
        base = self
        if merged != self.scope:
            base = CorpusHandle(self.store, self.user_id, self.run_id, merged, self.ledger)
        out = base.manifest()
        pattern = scope.get("path")
        if pattern:
            out = [d for d in out if fnmatch.fnmatch(d["path"], pattern)]
        return out

    def stat(self, doc_id: str, version: str | None = None) -> dict[str, Any] | None:
        doc = self._check(doc_id, version, "stat")
        if not doc:
            return None
        d = doc.summary()
        d.update({"acl": doc.acl, "meta": doc.meta})
        return d

    def outline(self, doc_id: str, version: str | None = None) -> list[dict[str, Any]]:
        doc = self._check(doc_id, version, "outline")
        if not doc:
            return []
        self.ledger.record(doc.doc_id, doc.version, 0, len(doc.text), "outline")
        return doc.structure.get("sections", [])

    # ---- read -------------------------------------------------------------
    def read_slice(self, doc_id: str, start: int, end: int,
                   version: str | None = None) -> dict[str, Any]:
        doc = self._check(doc_id, version, "read_slice")
        if not doc:
            return {"error": "not found or not entitled"}
        start = max(0, int(start))
        end = min(len(doc.text), int(end), start + self.MAX_SLICE)
        self.ledger.record(doc.doc_id, doc.version, start, end, "read_slice")
        return {"doc_id": doc.doc_id, "version": doc.version, "start": start, "end": end,
                "text": doc.text[start:end], "title": doc.title}

    def read(self, doc_id: str, version: str | None = None) -> dict[str, Any]:
        doc = self._check(doc_id, version, "read_slice")
        if not doc:
            return {"error": "not found or not entitled"}
        end = min(len(doc.text), self.MAX_SLICE)
        self.ledger.record(doc.doc_id, doc.version, 0, end, "read_slice")
        return {"doc_id": doc.doc_id, "version": doc.version, "start": 0, "end": end,
                "text": doc.text[:end], "title": doc.title,
                "truncated": len(doc.text) > end, "chars": len(doc.text)}

    # ---- search -----------------------------------------------------------
    def grep(self, pattern: str, scope: dict[str, Any] | None = None,
             max_hits: int = 50) -> list[dict[str, Any]]:
        max_hits = min(int(max_hits), self.MAX_GREP_HITS)
        merged = dict(self.scope)
        for key in ("doc_ids", "sources", "include_superseded"):
            if scope and key in scope:
                merged[key] = scope[key]
        docs = self.store.all_documents(include_superseded=bool(merged.get("include_superseded")))
        hits: list[dict[str, Any]] = []
        for doc in docs:
            if not self._in_scope(doc, merged) or not self.store.can_access(self.user_id, doc):
                continue
            self.store.audit(self.user_id, self.run_id, "grep", f"{doc.doc_id}@{doc.version}", True, pattern)
            for h in grep_text(doc.text, pattern, max_hits=max(1, max_hits - len(hits))):
                self.ledger.record(doc.doc_id, doc.version, h["start"], h["end"], "grep")
                hits.append({"doc_id": doc.doc_id, "version": doc.version,
                             "title": doc.title, **h})
                if len(hits) >= max_hits:
                    return hits
        return hits

    # ---- typed helpers used by the scripted reference policy --------------
    def find_marker(self, marker: str, scope: dict[str, Any] | None = None) -> list[dict[str, Any]]:
        return self.grep(r"\[" + re.escape(marker) + r":[^\]]+\]", scope=scope, max_hits=self.MAX_GREP_HITS)
