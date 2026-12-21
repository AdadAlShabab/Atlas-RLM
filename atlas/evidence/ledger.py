"""Coverage ledger: reconcile what a run examined against the scope manifest."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


@dataclass
class CoverageLedger:
    scope: dict[str, Any]
    examined: dict[str, set[tuple[int, int]]] = field(default_factory=dict)
    versions: dict[str, str] = field(default_factory=dict)
    skipped: dict[str, str] = field(default_factory=dict)
    ops: int = 0
    reads: int = 0
    bytes_read: int = 0

    def record(self, doc_id: str, version: str, start: int, end: int, op: str) -> None:
        self.ops += 1
        self.versions[doc_id] = version
        if op in {"read_slice", "grep", "outline"}:
            self.examined.setdefault(doc_id, set()).add((int(start), int(end)))
            if op == "read_slice":
                self.reads += 1
                self.bytes_read += max(0, int(end) - int(start))

    def skip(self, doc_id: str, reason: str) -> None:
        self.skipped[doc_id] = reason

    def report(self, manifest: list[dict[str, Any]]) -> dict[str, Any]:
        total = len(manifest)
        covered = [d["doc_id"] for d in manifest if self.examined.get(d["doc_id"])]
        missing = [d["doc_id"] for d in manifest if d["doc_id"] not in self.examined]
        for doc_id in missing:
            self.skipped.setdefault(doc_id, "not examined")
        covered_chars = 0
        total_chars = 0
        per_doc = []
        for d in manifest:
            chars = max(1, int(d.get("chars") or 1))
            spans = sorted(self.examined.get(d["doc_id"], set()))
            union = 0
            cur_s, cur_e = -1, -1
            for s, e in spans:
                if s > cur_e:
                    if cur_e > 0:
                        union += cur_e - cur_s
                    cur_s, cur_e = s, e
                else:
                    cur_e = max(cur_e, e)
            if cur_e > 0:
                union += cur_e - cur_s
            union = min(union, chars)
            total_chars += chars
            covered_chars += union
            per_doc.append({"doc_id": d["doc_id"], "version": self.versions.get(d["doc_id"], ""),
                            "chars": chars, "covered_chars": union,
                            "coverage": round(union / chars, 4),
                            "skipped": self.skipped.get(d["doc_id"], "")})
        return {
            "scope": self.scope,
            "manifest_docs": total,
            "examined_docs": len(covered),
            "doc_coverage": round(len(covered) / total, 4) if total else 0.0,
            "char_coverage": round(covered_chars / total_chars, 4) if total_chars else 0.0,
            "missing_docs": missing,
            "skipped": self.skipped,
            "ops": self.ops,
            "reads": self.reads,
            "bytes_read": self.bytes_read,
            "per_doc": per_doc,
            "complete": len(missing) == 0,
        }
