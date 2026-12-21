"""Rule-first task classifier. A trained router can replace the weights later."""
from __future__ import annotations

import re
from typing import Any

EXHAUSTIVE = ["all", "every", "each", "complete", "exhaustive", "missing", "gap", "audit",
              "coverage", "portfolio", "across", "entire", "whole corpus", "list every"]
AGG = ["how many", "count", "total", "trend", "sum", "average", "median", "per month", "by service"]
MULTIHOP = ["compare", "cross-reference", "which documents", "both", "and which", "link",
            "together", "correlate", "contradict"]
LOOKUP = ["what is", "who is", "when did", "where is", "which contract", "find the", "what does"]


def classify(question: str) -> dict[str, Any]:
    q = question.lower()
    scores = {"lookup": 0.2, "multihop": 0.0, "aggregation": 0.0, "exhaustive": 0.0}
    signals: list[str] = []
    for term in EXHAUSTIVE:
        if re.search(r"\b" + re.escape(term) + r"\b", q):
            scores["exhaustive"] += 0.22
            signals.append(f"exhaustive:{term}")
    for term in AGG:
        if term in q:
            scores["aggregation"] += 0.25
            signals.append(f"aggregation:{term}")
    for term in MULTIHOP:
        if term in q:
            # Comparison is the strongest multi-hop signal; entity ids alone are
            # common in comparison questions and must not win the lookup score.
            scores["multihop"] += 0.5 if term == "compare" else 0.2
            signals.append(f"multihop:{term}")
    for term in LOOKUP:
        if term in q:
            scores["lookup"] += 0.15
            signals.append(f"lookup:{term}")
    if re.search(r"\b[A-Z]{2,4}-\d{2,5}\b", question):
        scores["lookup"] += 0.25
        signals.append("entity-id")
    if len(question.split()) < 8:
        scores["lookup"] += 0.1
    if re.search(r"\b(all|every)\b.*\b(contract|policy|ticket|file|document)", q):
        scores["exhaustive"] += 0.2
    if scores["aggregation"] or scores["exhaustive"]:
        scores["lookup"] = max(0.0, scores["lookup"] - 0.2)
    kind = max(scores, key=scores.get)
    total = sum(scores.values()) or 1.0
    return {"kind": kind, "confidence": round(scores[kind] / total, 3), "scores": scores,
            "signals": signals[:8]}
