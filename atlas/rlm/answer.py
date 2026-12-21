"""Answer protocol: structured variable, schema validation, claim normalisation."""
from __future__ import annotations

import re
from typing import Any

from atlas.corpus.store import Store

REQUIRED_CLAIM = ("doc_id", "version", "start", "end", "quote", "claim")


def normalize_ws(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip().lower()


def validate_answer(store: Store, user_id: str, raw: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
    """Return (normalized answer, problems). Does not raise."""
    problems: list[str] = []
    content = raw.get("content")
    if not isinstance(content, str) or not content.strip():
        problems.append("missing content")
        content = str(content or "")
    claims_in = raw.get("claims") or []
    if not isinstance(claims_in, list):
        problems.append("claims is not a list")
        claims_in = []
    claims: list[dict[str, Any]] = []
    for i, c in enumerate(claims_in):
        if not isinstance(c, dict):
            problems.append(f"claim {i} is not an object")
            continue
        missing = [k for k in REQUIRED_CLAIM if k not in c]
        if missing:
            problems.append(f"claim {i} missing {missing}")
            continue
        doc = store.get(str(c["doc_id"]), str(c["version"]))
        if not doc:
            problems.append(f"claim {i} cites unknown document/version")
            continue
        if not store.can_access(user_id, doc):
            problems.append(f"claim {i} cites a document the caller cannot access")
            continue
        try:
            start, end = int(c["start"]), int(c["end"])
        except (TypeError, ValueError):
            problems.append(f"claim {i} has non-integer offsets")
            continue
        if start < 0 or end <= start or end > len(doc.text):
            problems.append(f"claim {i} has out-of-range offsets")
            continue
        span = doc.text[start:end]
        quote = str(c["quote"])
        if normalize_ws(quote) not in normalize_ws(span):
            problems.append(f"claim {i} quote not found in cited span")
            continue
        claims.append({
            "doc_id": doc.doc_id, "version": doc.version, "title": doc.title,
            "start": start, "end": end, "quote": quote[:1000],
            "claim": str(c["claim"])[:1000],
            "supported": True,
        })
    return {"content": content, "claims": claims,
            "incomplete": bool(raw.get("incomplete", False)),
            "notes": raw.get("notes", "")}, problems
