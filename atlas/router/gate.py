"""Model capability gate.

RLM mode unlocks only when the configured model beats the RAG baseline on a
calibration suite by a configurable margin. The suite is a subset of Part C.
A weak model must fail this gate; a regression test proves the block works.
"""
from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Callable

from atlas.config import CONFIG, Config
from atlas.corpus.index import Retriever
from atlas.corpus.store import Store
from atlas.llm.registry import LLMRegistry
from atlas.rag.pipeline import RAGPipeline
from atlas.rlm.budgets import Budget
from atlas.rlm.engine import RLMEngine
from atlas.rlm.prompts import SYSTEM_PROMPT
from atlas.util import sha256

CALIBRATION_TASKS = ["D5", "D6", "D4", "D2"]


@dataclass
class GateReport:
    model: str
    template: str
    passed: bool
    rlm_score: float
    baseline_score: float
    margin: float
    per_task: list[dict[str, Any]]
    reason: str
    mock: bool

    def to_dict(self) -> dict[str, Any]:
        return {"model": self.model, "template": self.template, "passed": self.passed,
                "rlm_score": round(self.rlm_score, 4),
                "baseline_score": round(self.baseline_score, 4), "margin": self.margin,
                "per_task": self.per_task, "reason": self.reason, "mock": self.mock}


def _f1(pred: set[str], true: set[str]) -> float:
    if not pred and not true:
        return 1.0
    tp = len(pred & true)
    if tp == 0:
        return 0.0
    p, r = tp / len(pred), tp / len(true)
    return 2 * p * r / (p + r)


def _relative_count(pred: float, true: float) -> float:
    if true == 0:
        return 1.0 if pred == 0 else 0.0
    return max(0.0, 1.0 - abs(pred - true) / true)


def _rlm_score(task: dict[str, Any], result: Any) -> float:
    findings = (result.answer or {}).get("findings") or {}
    exp = task["expected"]
    if task["kind"] == "lookup":
        text = (result.answer or {}).get("content", "")
        target = str(exp.get("termination_days"))
        return 1.0 if target and target in text else 0.0
    if task["kind"] == "aggregation":
        return 1.0 if findings.get("counts", {}).get("alpha") == exp["alpha"] else 0.0
    if task["kind"] == "codescan":
        pred = findings.get("counts", {})
        true = exp["counts"]
        scores = [_relative_count(pred.get(k, 0), v) for k, v in true.items()]
        return sum(scores) / len(scores) if scores else 0.0
    if task["kind"] == "compliance_gap":
        pred = set(findings.get("missing", []))
        return _f1(pred, set(exp["missing"]))
    return 0.0


def _baseline_score(task: dict[str, Any], rag: Any) -> float:
    """What the RAG top-k actually surfaces, not what a model claims."""
    hits = rag.hits
    text = "\n".join(h.text for h in hits)
    exp = task["expected"]
    if task["kind"] == "lookup":
        return 1.0 if exp.get("doc_id") in {h.doc_id for h in hits} else 0.0
    if task["kind"] == "aggregation":
        visible = len(re.findall(r"\[ERROR:[A-Z0-9_]+\]", text))
        # Count only alpha's visible events.
        alpha = len(re.findall(r"\[ERROR:[A-Z0-9_]+\][^\n]*service=alpha", text))
        return min(1.0, alpha / exp["alpha"]) if exp["alpha"] else 0.0
    if task["kind"] == "codescan":
        visible = len(re.findall(r"\[DEPRECATED:[^\]]+\]", text))
        true_total = sum(exp["counts"].values())
        return min(1.0, visible / true_total) if true_total else 0.0
    if task["kind"] == "compliance_gap":
        # Derive missing controls from the retrieved policy subset.
        present = set(re.findall(r"\[CONTROL:([^\]]+)\]", text))
        controls = set(task.get("params", {}).get("controls", []))
        pred = controls - present
        return _f1(pred, set(exp["missing"]))
    return 0.0


def run_gate(store: Store, bundle: dict[str, Any], config: Config = CONFIG, *,
             model: str | None = None, margin: float = 0.15,
             rlm_runner: Callable[[dict[str, Any]], Any] | None = None,
             retriever: Retriever | None = None, persist: bool = True) -> GateReport:
    model = model or config.root_model
    truth = bundle.get("truth", bundle)
    tasks = [t for t in truth["tasks"] if t["task_id"] in CALIBRATION_TASKS]
    llm = LLMRegistry(config)
    rag = RAGPipeline(store, config, retriever=retriever, llm=llm)
    engine = RLMEngine(store, config, llm=llm)
    per_task = []
    for task in tasks:
        rag_result = rag.answer(task["question"], task["user"], scope=task.get("scope"), k=8)
        baseline = _baseline_score(task, rag_result)
        if rlm_runner is not None:
            result = rlm_runner(task)
        else:
            budget = Budget(max_iterations=8, max_sub_calls=30,
                            max_usd=min(0.75, config.default_budget_usd),
                            wall_clock_s=120)
            result = engine.run(task, task["user"], budget=budget)
        score = _rlm_score(task, result)
        per_task.append({"task_id": task["task_id"], "kind": task["kind"],
                         "rlm": round(score, 4), "baseline": round(baseline, 4),
                         "status": getattr(result, "status", "unknown")})
    rlm_score = sum(t["rlm"] for t in per_task) / len(per_task) if per_task else 0.0
    baseline_score = sum(t["baseline"] for t in per_task) / len(per_task) if per_task else 0.0
    passed = rlm_score >= baseline_score + margin
    reason = (f"RLM score {rlm_score:.3f} vs RAG baseline {baseline_score:.3f} "
              f"(margin {margin:.2f}) -> {'PASS' if passed else 'BLOCKED'}")
    report = GateReport(model=model, template=sha256(SYSTEM_PROMPT)[:12], passed=passed,
                        rlm_score=rlm_score, baseline_score=baseline_score, margin=margin,
                        per_task=per_task, reason=reason, mock=llm.is_mock)
    if persist:
        store.save_gate(model, report.template, passed, rlm_score, baseline_score, margin,
                        report.to_dict())
    return report
