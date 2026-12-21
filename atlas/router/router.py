"""Task router with a capability gate and a pre-flight estimate."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from atlas.config import CONFIG, Config
from atlas.corpus.store import Store
from atlas.router.classifier import classify
from atlas.rlm.prompts import SYSTEM_PROMPT
from atlas.util import sha256


@dataclass
class Decision:
    kind: str
    route: str
    reason: str
    needs_gate: bool
    estimate: dict[str, Any]

    def to_dict(self) -> dict[str, Any]:
        return {"kind": self.kind, "route": self.route, "reason": self.reason,
                "needs_gate": self.needs_gate, "estimate": self.estimate}


def estimate(route: str, corpus_docs: int, kind: str, mock: bool) -> dict[str, Any]:
    if route == "rag":
        tokens, seconds = 4_500, 0.8
    elif route == "hybrid":
        docs = min(8, corpus_docs)
        tokens, seconds = docs * 2_000 + 20_000, docs * 0.8
    else:
        tokens, seconds = corpus_docs * 1_500 + 30_000, corpus_docs * 0.35
    # Rough USD estimate at the default price of $1/M input and $4/M output.
    usd = 0.0 if mock else tokens / 1_000_000 * 2.5
    return {"route": route, "kind": kind, "tokens_estimate": tokens,
            "latency_s_estimate": round(seconds, 1), "cost_usd_estimate": round(usd, 4),
            "mock_backend": mock,
            "note": "Estimate only. Actual cost is metered per call and capped by the budget."}


class TaskRouter:
    def __init__(self, store: Store, config: Config = CONFIG):
        self.store = store
        self.config = config

    def gate_status(self, model: str | None = None) -> dict[str, Any]:
        model = model or self.config.root_model
        template = sha256(SYSTEM_PROMPT)[:12]
        result = self.store.get_gate(model, template)
        if not result:
            return {"passed": False, "reason": "capability gate not run for this model/template"}
        if not result["passed"]:
            return {"passed": False, "reason": "capability gate failed; RLM mode is locked",
                    "detail": result}
        return {"passed": True, "reason": "capability gate passed", "detail": result}

    def decide(self, question: str | None = None, kind: str | None = None,
               corpus_docs: int = 100, force_route: str | None = None,
               mock: bool = True) -> Decision:
        cls = classify(question or "") if not kind else {"kind": kind, "confidence": 1.0}
        kind = cls["kind"]
        gate = self.gate_status()
        if force_route in {"rag", "rlm", "hybrid"}:
            route = force_route
            reason = "route forced by caller"
        elif kind == "lookup":
            route, reason = "rag", "lookup-shaped task: RAG is cheaper and faster"
        elif kind in {"multihop"}:
            route, reason = ("hybrid", "multi-hop task: retrieve candidates, then reason over them")
        elif kind in {"aggregation", "exhaustive", "contract_review", "compliance_gap",
                      "log_sweep", "codescan", "version"}:
            route, reason = ("rlm", "needs completeness or aggregation over the scope")
        else:
            route, reason = "hybrid", "default hybrid for mixed tasks"
        if route in {"rlm", "hybrid"} and not gate["passed"]:
            route = "rag"
            reason = f"{reason}; downgraded to RAG because {gate['reason']}"
        return Decision(kind=kind, route=route, reason=reason,
                        needs_gate=route in {"rlm", "hybrid"},
                        estimate=estimate(route, corpus_docs, kind, mock))

    def route_rag(self, question: str, user_id: str) -> dict[str, Any]:
        from atlas.rag.pipeline import RAGPipeline
        result = RAGPipeline(self.store, self.config).answer(question, user_id)
        return result.to_dict()
