"""Claim verifier. Lexical span check by default; optional LLM judge."""
from __future__ import annotations

import re
from typing import Any

from atlas.corpus.store import Store
from atlas.llm.registry import LLMRegistry


def lexical_support(claim: dict[str, Any], span: str) -> bool:
    quote = re.sub(r"\s+", " ", claim.get("quote", "")).strip().lower()
    return bool(quote) and quote in re.sub(r"\s+", " ", span).lower()


def verify_claims(store: Store, claims: list[dict[str, Any]], llm: LLMRegistry | None = None) -> dict[str, Any]:
    checked = []
    for c in claims:
        doc = store.get(c["doc_id"], c["version"])
        span = doc.text[c["start"]:c["end"]] if doc else ""
        ok = bool(doc) and lexical_support(c, span)
        judge = None
        if llm is not None and not llm.is_mock and ok:
            prompt = (f"Claim: {c['claim']}\n\nSpan:\n{span[:2000]}\n\n"
                      "Does the span support the claim? Answer only yes or no.")
            judge = llm.complete("sub", "You verify citations. Answer yes or no.",
                                 prompt, max_tokens=5).text.strip().lower().startswith("y")
            ok = judge
        checked.append({**c, "verified": ok, "judge": judge})
    supported = sum(1 for c in checked if c["verified"])
    return {
        "claims": checked,
        "supported": supported,
        "total": len(checked),
        "support_rate": round(supported / len(checked), 4) if checked else 0.0,
        "unsupported_claims": [c["claim"] for c in checked if not c["verified"]],
    }
