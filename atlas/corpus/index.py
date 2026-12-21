"""BM25 + dense-lite + rerank retrieval. ACL filtering happens BEFORE scoring.

This makes the common post-retrieval filtering leak impossible. Dense-lite is
a hashed bag-of-words cosine, not a neural embedding; replace it with a real
embedding store (pgvector/Qdrant) without changing the interface.
"""
from __future__ import annotations

import hashlib
import math
import re
from collections import Counter
from dataclasses import dataclass
from typing import Any, Iterable

from atlas.corpus.store import Store
from atlas.util import tokenize

DIM = 512


@dataclass
class Hit:
    doc_id: str
    version: str
    start: int
    end: int
    text: str
    heading: str
    score: float
    source: str
    title: str
    lexical: float = 0.0
    dense: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id, "version": self.version, "start": self.start,
            "end": self.end, "text": self.text, "heading": self.heading,
            "score": round(self.score, 4), "source": self.source, "title": self.title,
            "lexical": round(self.lexical, 4), "dense": round(self.dense, 4),
        }


def _dense_vec(text: str) -> list[float]:
    vec = [0.0] * DIM
    for tok in tokenize(text):
        # Python's built-in hash() is salted per process. Use a stable digest so
        # retrieval scores and gate baselines replay across runs.
        bucket = int.from_bytes(hashlib.blake2b(tok.encode("utf-8"), digest_size=8).digest(),
                                "big") % DIM
        vec[bucket] += 1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


def _cos(a: list[float], b: list[float]) -> float:
    return sum(x * y for x, y in zip(a, b))


class Retriever:
    def __init__(self, store: Store):
        self.store = store
        self._chunks: list[dict[str, Any]] | None = None
        self._df: Counter[str] = Counter()
        self._avgdl = 0.0

    def build(self) -> None:
        chunks = self.store.all_chunks()
        self._chunks = chunks
        df: Counter[str] = Counter()
        total = 0
        for ch in chunks:
            toks = set(tokenize(ch["text"]))
            df.update(toks)
            total += len(tokenize(ch["text"]))
        self._df = df
        self._avgdl = total / max(1, len(chunks))

    @property
    def chunks(self) -> list[dict[str, Any]]:
        if self._chunks is None:
            self.build()
        assert self._chunks is not None
        return self._chunks

    def _allowed(self, user_id: str, scope: dict[str, Any] | None,
                 include_superseded: bool = False) -> set[tuple[str, str]]:
        groups = set(self.store.groups_for(user_id)) | ({"admin"} if user_id == "admin" else set())
        scope = scope or {}
        scope_docs = set(scope.get("doc_ids") or [])
        sources = set(scope.get("sources") or [])
        versions = scope.get("versions") or {}
        allowed: set[tuple[str, str]] = set()
        for doc in self.store.all_documents(include_superseded=True):
            if not (groups & set(doc.acl)):
                continue
            if scope_docs and doc.doc_id not in scope_docs:
                continue
            if sources and doc.source not in sources:
                continue
            if versions.get(doc.doc_id, doc.version) != doc.version:
                continue
            if not include_superseded and doc.status != "active":
                continue
            allowed.add((doc.doc_id, doc.version))
        return allowed

    def search(self, query: str, user_id: str, k: int = 8,
               scope: dict[str, Any] | None = None, mode: str = "hybrid",
               include_superseded: bool = False) -> list[Hit]:
        if self._chunks is None:
            self.build()
        allowed = self._allowed(user_id, scope, include_superseded)
        q_tokens = tokenize(query)
        q_vec = _dense_vec(query)
        n = max(1, len(self.chunks))
        k1, b = 1.5, 0.75
        scored: list[Hit] = []
        for ch in self.chunks:
            if (ch["doc_id"], ch["version"]) not in allowed:
                continue
            toks = tokenize(ch["text"])
            tf = Counter(toks)
            dl = len(toks) or 1
            bm25 = 0.0
            for t in q_tokens:
                if t not in tf:
                    continue
                idf = math.log(1 + (n - self._df[t] + 0.5) / (self._df[t] + 0.5))
                bm25 += idf * (tf[t] * (k1 + 1)) / (tf[t] + k1 * (1 - b + b * dl / max(1.0, self._avgdl)))
            dense = _cos(q_vec, _dense_vec(ch["text"])) if mode != "bm25" else 0.0
            lex_norm = bm25 / (bm25 + 4.0) if bm25 else 0.0
            phrase = 0.15 if query.lower() in ch["text"].lower() else 0.0
            heading_bonus = 0.1 if any(t in ch["heading"].lower() for t in q_tokens if len(t) > 3) else 0.0
            score = 0.6 * lex_norm + 0.25 * dense + phrase + heading_bonus if mode != "bm25" else lex_norm + phrase
            if score <= 0:
                continue
            scored.append(Hit(ch["doc_id"], ch["version"], ch["start"], ch["end"], ch["text"],
                              ch["heading"], score, ch["source"], ch["title"], bm25, dense))
        scored.sort(key=lambda h: h.score, reverse=True)
        return scored[:k]

    def scoped_candidates(self, query: str, user_id: str, scope: dict[str, Any],
                          k_docs: int = 8, per_doc: int = 3) -> list[dict[str, Any]]:
        """Select a document scope for the RLM stage and report recall later."""
        hits = self.search(query, user_id, k=max(k_docs * per_doc, 24), scope=scope)
        chosen: dict[tuple[str, str], dict[str, Any]] = {}
        for h in hits:
            key = (h.doc_id, h.version)
            if key not in chosen:
                chosen[key] = {"doc_id": h.doc_id, "version": h.version, "title": h.title,
                               "score": h.score, "snippet": h.text[:300]}
            if len(chosen) >= k_docs:
                break
        return list(chosen.values())

def merge_scope(base: dict[str, Any], docs: Iterable[dict[str, Any]]) -> dict[str, Any]:
    out = dict(base)
    out["doc_ids"] = [d["doc_id"] for d in docs]
    out["versions"] = {d["doc_id"]: d["version"] for d in docs}
    return out


def grep_text(text: str, pattern: str, max_hits: int = 20, flags: int = re.IGNORECASE) -> list[dict[str, Any]]:
    out = []
    try:
        rx = re.compile(pattern, flags)
    except re.error as exc:
        raise ValueError(f"invalid regex: {exc}") from exc
    for m in rx.finditer(text):
        out.append({"start": m.start(), "end": m.end(), "match": m.group(0)[:200]})
        if len(out) >= max_hits:
            break
    return out
