"""Unified task service: classify, estimate, route, execute, escalate, fall back."""
from __future__ import annotations

from typing import Any

from atlas.config import CONFIG, Config
from atlas.corpus.index import Retriever, merge_scope
from atlas.corpus.store import Store
from atlas.llm.registry import LLMRegistry
from atlas.rag.pipeline import RAGPipeline
from atlas.rlm.budgets import Budget
from atlas.rlm.engine import RLMEngine
from atlas.router.router import TaskRouter
from atlas.util import new_id


class AtlasService:
    def __init__(self, store: Store, config: Config = CONFIG,
                 retriever: Retriever | None = None, llm: LLMRegistry | None = None):
        self.store = store
        self.config = config
        self.retriever = retriever or Retriever(store)
        self.llm = llm or LLMRegistry(config)
        self.router = TaskRouter(store, config)
        self.rag = RAGPipeline(store, config, self.retriever, self.llm)
        self.engine = RLMEngine(store, config, self.llm)

    def estimate(self, question: str, kind: str | None = None) -> dict[str, Any]:
        n = len([d for d in self.store.all_documents() if d.status == "active"])
        decision = self.router.decide(question, kind=kind, corpus_docs=n, mock=self.llm.is_mock)
        return decision.to_dict()

    def ask(self, question: str, user_id: str, *, kind: str | None = None,
            scope: dict[str, Any] | None = None, params: dict[str, Any] | None = None,
            force_route: str | None = None, budget_usd: float | None = None,
            approved: bool = True, high_stakes: bool = False,
            driver: str = "auto", on_event=None) -> dict[str, Any]:
        n = len([d for d in self.store.all_documents() if d.status == "active"])
        decision = self.router.decide(question, kind=kind, corpus_docs=n,
                                      force_route=force_route, mock=self.llm.is_mock)
        est = decision.estimate
        if not approved and est["cost_usd_estimate"] > 0.10:
            return {"status": "awaiting_approval", "routing": decision.to_dict(),
                    "estimate": est, "answer": None}
        self.store.audit(user_id, new_id("route"), "route", decision.kind, True,
                         f"{decision.route}: {decision.reason}")
        task = {"question": question, "kind": kind or decision.kind,
                "scope": scope or {}, "params": params or {}}
        budget = Budget(
            max_iterations=self.config.max_iterations,
            max_sub_calls=self.config.max_sub_calls,
            max_usd=min(budget_usd or self.config.default_budget_usd, self.config.hard_budget_usd),
            wall_clock_s=self.config.wall_clock_s,
        )
        route = decision.route
        result: dict[str, Any]
        if route == "rag":
            rag = self.rag.answer(question, user_id, scope=scope)
            result = rag.to_dict()
            result["kind"] = decision.kind
            result["routing"] = decision.to_dict()
            if rag.confidence < 0.3 and decision.kind in {"lookup", "multihop"}:
                gate = self.router.gate_status()
                if gate["passed"]:
                    rlm = self.engine.run(task, user_id, scope=scope, budget=budget,
                                          driver=driver, on_event=on_event)
                    result = rlm.to_dict()
                    result["route"] = "rag->rlm"
                    result["routing"] = {**decision.to_dict(),
                                         "route": "rag->rlm",
                                         "reason": "low RAG confidence; escalated to RLM"}
        elif route == "hybrid":
            candidates = self.retriever.scoped_candidates(question, user_id, scope or {}, k_docs=8)
            scoped = merge_scope(scope or {}, candidates)
            rlm = self.engine.run(task, user_id, scope=scoped, budget=budget, driver=driver,
                                  on_event=on_event)
            result = rlm.to_dict()
            result["route"] = "hybrid"
            result["routing"] = decision.to_dict()
            result["coverage"]["candidate_docs"] = [c["doc_id"] for c in candidates]
            result["coverage"]["candidate_count"] = len(candidates)
            result["coverage"]["note"] = ("Candidates come from BM25+dense; the candidate recall "
                                          "is measured in the evaluation harness. RLM then "
                                          "reads every candidate in scope.")
        else:
            rlm = self.engine.run(task, user_id, scope=scope, budget=budget, driver=driver,
                                  on_event=on_event)
            result = rlm.to_dict()
            result["routing"] = decision.to_dict()
            if rlm.status == "failed" and decision.kind == "lookup":
                rag = self.rag.answer(question, user_id, scope=scope)
                result = rag.to_dict()
                result["route"] = "rlm->rag-fallback"
                result["routing"] = {**decision.to_dict(), "route": "rlm->rag-fallback"}
        if high_stakes and route in {"rlm", "hybrid"} and result.get("status") != "failed":
            second_budget = Budget(
                max_iterations=self.config.max_iterations,
                max_sub_calls=self.config.max_sub_calls,
                max_usd=min(budget_usd or self.config.default_budget_usd,
                            self.config.hard_budget_usd),
                wall_clock_s=self.config.wall_clock_s,
            )
            second = self.engine.run(task, user_id, scope=scope, budget=second_budget,
                                     driver=driver, on_event=on_event)
            result["consensus"] = {
                "runs": 2,
                "agree": second.answer.get("content") == result["answer"].get("content"),
                "second_run_id": second.run_id,
                "second_status": second.status,
                "disagreement": None if second.answer.get("content") == result["answer"].get("content")
                else {"first": result["answer"].get("content", "")[:800],
                      "second": second.answer.get("content", "")[:800]},
            }
        return result
