"""Multi-seed RAG vs RLM experiments on the synthetic enterprise corpus.

What is measured here is pipeline behaviour: retrieval coverage, exactness of
code-driven aggregation, version choice, and ACL leakage. With the offline
scripted policy, model quality is deliberately NOT measured. Set
ATLAS_MODEL_BACKEND=openai to replace the scripted root with a real model.
"""
from __future__ import annotations

import json
import math
import shutil
import statistics
import time
from pathlib import Path
from typing import Any

from atlas.config import CONFIG
from atlas.corpus.index import Retriever
from atlas.corpus.store import Store
from atlas.demo.seed import USERS, seed
from atlas.rag.pipeline import RAGPipeline
from atlas.rlm.budgets import Budget
from atlas.rlm.engine import RLMEngine
from atlas.util import now_iso, write_json, json_dumps

SEEDS = [7, 11, 19]
DATA = Path("data/study")
T_VALUES = {2: 12.706, 3: 4.303, 4: 3.182, 5: 2.776, 6: 2.571}


def _ci(values: list[float]) -> tuple[float, float]:
    if not values:
        return 0.0, 0.0
    mean = statistics.fmean(values)
    if len(values) < 2:
        return mean, 0.0
    sd = statistics.stdev(values)
    t = T_VALUES.get(len(values), 1.96)
    return mean, t * sd / math.sqrt(len(values))


def _fmt(values: list[float], pct: bool = True) -> str:
    m, c = _ci(values)
    if pct:
        return f"{m * 100:.1f}% ± {c * 100:.1f}"
    return f"{m:.3f} ± {c:.3f}"


def _fixed_chunks(text: str, size: int = 400) -> list[tuple[int, int]]:
    return [(i, min(len(text), i + size)) for i in range(0, len(text), size)]


def _run_rlm(engine: RLMEngine, task: dict[str, Any], user: str, scope: dict | None = None,
             budget_usd: float = 0.5) -> Any:
    budget = Budget(max_iterations=10, max_sub_calls=40, max_usd=budget_usd, wall_clock_s=120)
    return engine.run(task, user, scope=scope, budget=budget)


def one_seed(seed_value: int) -> dict[str, Any]:
    DATA.mkdir(parents=True, exist_ok=True)
    db = DATA / f"seed_{seed_value}.db"
    truth_path = DATA / f"seed_{seed_value}_truth.json"
    if db.exists():
        db.unlink()
    bundle = seed(str(db), str(truth_path), reset=True, seed=seed_value)
    truth = bundle.truth
    store = Store(str(db))
    retriever = Retriever(store)
    retriever.build()
    rag = RAGPipeline(store, CONFIG, retriever)
    engine = RLMEngine(store, CONFIG)

    tasks = {t["task_id"]: t for t in truth["tasks"]}
    d1 = tasks["D1"]
    d3 = tasks["D3"]
    d7 = tasks["D7"]

    # --- exhaustive / completeness ---
    relevant = set(d1["expected"]["missing_termination"]) | set(d1["expected"]["missing_indemnity"])
    metrics: dict[str, Any] = {"seed": seed_value, "relevant_docs": len(relevant)}
    for k in (5, 10, 20, 50):
        hits = retriever.search(d1["question"], "auditor", k=k, scope=d1["scope"])
        got = {h.doc_id for h in hits}
        metrics[f"rag_recall_{k}"] = len(got & relevant) / len(relevant) if relevant else 0.0
        metrics[f"rag_all_relevant_{k}"] = 1.0 if relevant <= got else 0.0
    t0 = time.time()
    r1 = _run_rlm(engine, d1, "auditor", d1["scope"])
    metrics["rlm_d1_seconds"] = time.time() - t0
    f1 = r1.answer.get("findings") or {}
    metrics["rlm_exhaustive_exact"] = 1.0 if (
        set(f1.get("missing_termination", [])) == set(d1["expected"]["missing_termination"])
        and set(f1.get("missing_indemnity", [])) == set(d1["expected"]["missing_indemnity"])
        and set(f1.get("outliers", [])) == set(d1["expected"]["outliers"])) else 0.0
    metrics["rlm_coverage"] = r1.coverage.get("doc_coverage", 0.0)
    metrics["rlm_d1_claims"] = r1.evidence.get("total", 0)
    metrics["rlm_d1_support"] = r1.evidence.get("support_rate", 0.0)

    # --- aggregation ---
    true_total = d3["expected"]["total"]
    for k in (5, 10, 20):
        hits = retriever.search(d3["question"], "auditor", k=k, scope=d3["scope"])
        import re
        visible = sum(len(re.findall(r"\[ERROR:[A-Z0-9_]+\]", h.text)) for h in hits)
        metrics[f"rag_aggregation_visible_{k}"] = min(1.0, visible / true_total) if true_total else 0.0
    t0 = time.time()
    r3 = _run_rlm(engine, d3, "auditor", d3["scope"])
    metrics["rlm_d3_seconds"] = time.time() - t0
    f3 = r3.answer.get("findings") or {}
    total_pred = f3.get("total")
    metrics["rlm_aggregation_exact"] = 1.0 if total_pred == true_total else 0.0
    metrics["rlm_aggregation_error"] = (abs((total_pred or 0) - true_total) / true_total) if true_total else 1.0

    # --- lookup accuracy (8 entity questions) ---
    contracts = [t for t in truth["tasks"] if t["task_id"] == "D5"]
    caps = truth["contracts"]["caps"]
    term_days: dict[str, int] = {}
    for doc in store.all_documents():
        if doc.source != "contracts" or doc.status != "active":
            continue
        import re
        m = re.search(r"\[CLAUSE:TERMINATION_DAYS=(\d+)\]", doc.text)
        if m:
            term_days[doc.doc_id] = int(m.group(1))
    sample = sorted(term_days)[:: max(1, len(term_days) // 8)][:8]
    rag_hits = rlm_hits = 0
    rag_ms: list[float] = []
    rlm_ms: list[float] = []
    for doc_id in sample:
        q = f"What termination notice does {doc_id} require?"
        t0 = time.time()
        hits = retriever.search(q, "auditor", k=5, scope={"sources": ["contracts"]})
        rag_ms.append((time.time() - t0) * 1000)
        if hits and hits[0].doc_id == doc_id:
            rag_hits += 1
        task = {"question": q, "kind": "lookup", "scope": {"sources": ["contracts"]}}
        t0 = time.time()
        rr = _run_rlm(engine, task, "auditor", budget_usd=0.05)
        rlm_ms.append((time.time() - t0) * 1000)
        if str(term_days[doc_id]) + " days" in rr.answer.get("content", ""):
            rlm_hits += 1
    metrics["rag_lookup_top1"] = rag_hits / len(sample)
    metrics["rlm_lookup_accuracy"] = rlm_hits / len(sample)
    metrics["rag_lookup_ms"] = statistics.fmean(rag_ms)
    metrics["rlm_lookup_ms"] = statistics.fmean(rlm_ms)

    # --- version / staleness on the 10 versioned contracts ---
    versioned = [d.doc_id for d in store.all_documents()
                 if d.source == "contracts" and d.superseded_by and d.status == "superseded"]
    rag_ok = rlm_ok = 0
    for doc_id in versioned[:8]:
        active = store.get(doc_id)
        if not active:
            continue
        q = f"What is the effective indemnity cap for {doc_id} after amendments?"
        hits = retriever.search(q, "auditor", k=5, scope={"sources": ["contracts"]},
                                include_superseded=True)
        if hits and hits[0].doc_id == doc_id and hits[0].version == active.version:
            rag_ok += 1
        task = {"question": q, "kind": "version",
                "scope": {"sources": ["contracts"], "doc_ids": [doc_id]},
                "params": {"pattern": r"\[CLAUSE:INDEMNITY_CAP=([^\]]+)\]"}}
        rr = _run_rlm(engine, task, "auditor", budget_usd=0.05)
        if str(caps.get(doc_id)) in rr.answer.get("content", ""):
            rlm_ok += 1
    n_versioned = len(versioned[:8])
    metrics["rag_version_accuracy"] = rag_ok / n_versioned if n_versioned else 0.0
    metrics["rlm_version_accuracy"] = rlm_ok / n_versioned if n_versioned else 0.0
    stale_hits = total_hits = 0
    for doc_id in versioned[:8]:
        active = store.get(doc_id)
        if not active:
            continue
        q = f"What is the effective indemnity cap for {doc_id} after amendments?"
        hits = retriever.search(q, "auditor", k=5, scope={"sources": ["contracts"]},
                                include_superseded=True)
        total_hits += len(hits)
        stale_hits += sum(1 for h in hits if h.version != active.version)
    metrics["rag_stale_version_pollution"] = stale_hits / total_hits if total_hits else 0.0
    metrics["versioned_docs"] = n_versioned

    # --- ACL leak: late filtering vs pre-filtering ---
    groups = set(store.groups_for("bob"))
    queries = ["indemnification cap", "termination notice", "confidentiality",
               "liability cap", "data protection"]
    late_hits = 0
    late_leaks = 0
    pre_leaks = 0
    for q in queries:
        admin_hits = retriever.search(q, "admin", k=20)
        for h in admin_hits:
            doc = store.get(h.doc_id, h.version)
            late_hits += 1
            if doc and not (groups & set(doc.acl)):
                late_leaks += 1
        bob_hits = retriever.search(q, "bob", k=20)
        for h in bob_hits:
            doc = store.get(h.doc_id, h.version)
            if doc and not (groups & set(doc.acl)):
                pre_leaks += 1
    metrics["acl_late_filter_leak_rate"] = late_leaks / late_hits if late_hits else 0.0
    metrics["acl_prefilter_leak_rate"] = pre_leaks / (late_hits or 1)
    metrics["acl_leaked_passages"] = late_leaks

    # --- table integrity after chunking ---
    filings = [d for d in store.all_documents() if d.source == "filings"]
    struct_ok = fixed_ok = 0
    for doc in filings:
        marker = doc.text.find("[CLAUSE:TOTAL_REVENUE=")
        header = doc.text.find("| Segment | Revenue | Cost |")
        if marker < 0 or header < 0:
            continue
        chunks = store.chunks_for(doc.doc_id, doc.version)
        containing = [c for c in chunks if c["start"] <= marker < c["end"]]
        if containing and containing[0]["start"] <= header < containing[0]["end"]:
            struct_ok += 1
        for s, e in _fixed_chunks(doc.text, 400):
            if s <= marker < e:
                if s <= header < e:
                    fixed_ok += 1
                break
    metrics["table_integrity_structure"] = struct_ok / len(filings) if filings else 0.0
    metrics["table_integrity_fixed400"] = fixed_ok / len(filings) if filings else 0.0
    table_ok = 0
    table_sample = filings[:6]
    for doc in table_sample:
        task = {"question": f"What is the total revenue in {doc.doc_id}?", "kind": "table",
                "scope": {"sources": ["filings"], "doc_ids": [doc.doc_id]}}
        rr = _run_rlm(engine, task, "auditor", budget_usd=0.05)
        expected = truth["filings"]["total_revenue"].get(doc.doc_id)
        if expected is not None and str(expected) in rr.answer.get("content", ""):
            table_ok += 1
    metrics["rlm_table_accuracy"] = table_ok / len(table_sample) if table_sample else 0.0

    # --- RLM failure mode observed: summary output is large; verify partial rate ---
    metrics["rlm_partial_rate"] = 1.0 if r1.status != "complete" else 0.0
    metrics["rlm_claim_support"] = r1.evidence.get("support_rate", 0.0)
    metrics["corpus_docs"] = truth.get("unique_documents", 0)
    metrics["corpus_chars"] = truth.get("db_stats", {}).get("chars", 0)
    return metrics


def run_study(seeds: int = 3, write: bool = True) -> dict[str, Any]:
    seed_values = SEEDS[:max(1, seeds)]
    per_seed = []
    for s in seed_values:
        start = time.time()
        m = one_seed(s)
        m["wall_seconds"] = round(time.time() - start, 2)
        per_seed.append(m)
        print(f"[study] seed {s}: exhaustive RLM exact={m['rlm_exhaustive_exact']}, "
              f"aggregation exact={m['rlm_aggregation_exact']}, "
              f"lookup RAG@{1}={m['rag_lookup_top1']:.2f} RLM={m['rlm_lookup_accuracy']:.2f}")

    def col(key: str) -> list[float]:
        return [float(m[key]) for m in per_seed if key in m]

    summary = {
        "rag_recall_5": _fmt(col("rag_recall_5")),
        "rag_recall_10": _fmt(col("rag_recall_10")),
        "rag_recall_20": _fmt(col("rag_recall_20")),
        "rag_recall_50": _fmt(col("rag_recall_50")),
        "rag_all_relevant_10": _fmt(col("rag_all_relevant_10")),
        "rlm_exhaustive_exact": _fmt(col("rlm_exhaustive_exact")),
        "rlm_coverage": _fmt(col("rlm_coverage")),
        "rag_aggregation_visible_10": _fmt(col("rag_aggregation_visible_10")),
        "rlm_aggregation_exact": _fmt(col("rlm_aggregation_exact")),
        "rag_lookup_top1": _fmt(col("rag_lookup_top1")),
        "rlm_lookup_accuracy": _fmt(col("rlm_lookup_accuracy")),
        "rag_lookup_ms": f"{statistics.fmean(col('rag_lookup_ms')):.1f}",
        "rlm_lookup_ms": f"{statistics.fmean(col('rlm_lookup_ms')):.1f}",
        "rag_version_accuracy": _fmt(col("rag_version_accuracy")),
        "rlm_version_accuracy": _fmt(col("rlm_version_accuracy")),
        "rag_stale_version_pollution": _fmt(col("rag_stale_version_pollution")),
        "rlm_table_accuracy": _fmt(col("rlm_table_accuracy")),
        "acl_late_filter_leak_rate": _fmt(col("acl_late_filter_leak_rate")),
        "acl_prefilter_leak_rate": _fmt(col("acl_prefilter_leak_rate")),
        "table_integrity_structure": _fmt(col("table_integrity_structure")),
        "table_integrity_fixed400": _fmt(col("table_integrity_fixed400")),
        "rlm_claim_support": _fmt(col("rlm_claim_support")),
        "rlm_d1_seconds": f"{statistics.fmean(col('rlm_d1_seconds')):.2f}",
        "rlm_d3_seconds": f"{statistics.fmean(col('rlm_d3_seconds')):.2f}",
        "corpus_docs": int(statistics.fmean(col("corpus_docs"))),
        "corpus_chars": int(statistics.fmean(col("corpus_chars"))),
        "seeds": seed_values,
        "backend": CONFIG.model_backend,
        "note": ("Synthetic corpus. With the mock backend the root is a scripted reference "
                 "policy, so these numbers measure coverage and exactness of the harness, "
                 "not LLM reasoning quality."),
    }
    md = [
        "| Metric | Value (mean ± 95% CI) |",
        "|---|---|",
        f"| RAG evidence recall @5 (missing-clause docs) | {summary['rag_recall_5']}% |",
        f"| RAG evidence recall @10 | {summary['rag_recall_10']}% |",
        f"| RAG evidence recall @20 | {summary['rag_recall_20']}% |",
        f"| RAG evidence recall @50 | {summary['rag_recall_50']}% |",
        f"| RAG sees all relevant @10 | {summary['rag_all_relevant_10']}% |",
        f"| RLM exhaustive exact answer | {summary['rlm_exhaustive_exact']}% |",
        f"| RLM doc coverage | {summary['rlm_coverage']}% |",
        f"| RAG visible error events @10 (aggregation) | {summary['rag_aggregation_visible_10']}% |",
        f"| RLM aggregation exact | {summary['rlm_aggregation_exact']}% |",
        f"| RAG lookup top-1 | {summary['rag_lookup_top1']}% |",
        f"| RLM lookup accuracy | {summary['rlm_lookup_accuracy']}% |",
        f"| RAG lookup latency (mean) | {summary['rag_lookup_ms']} ms |",
        f"| RLM lookup latency (mean) | {summary['rlm_lookup_ms']} ms (RLM loses here) |",
        f"| RAG active-version top-1 | {summary['rag_version_accuracy']}% |",
        f"| RLM active-version accuracy | {summary['rlm_version_accuracy']}% |",
        f"| RAG stale-version pollution in top-5 | {summary['rag_stale_version_pollution']}% |",
        f"| RLM table answer accuracy | {summary['rlm_table_accuracy']}% |",
        f"| Late-filter ACL leak rate | {summary['acl_late_filter_leak_rate']}% |",
        f"| Pre-filter ACL leak rate | {summary['acl_prefilter_leak_rate']}% |",
        f"| Table integrity, structure chunks | {summary['table_integrity_structure']}% |",
        f"| Table integrity, fixed 400 chars | {summary['table_integrity_fixed400']}% |",
        f"| RLM claim support | {summary['rlm_claim_support']}% |",
        f"| RLM exhaustive wall time (s) | {summary['rlm_d1_seconds']} |",
        f"| Corpus documents / chars | {summary['corpus_docs']} / {summary['corpus_chars']:,} |",
        "",
        summary["note"],
    ]
    summary["summary_markdown"] = "\n".join(md)
    report = {"generated_at": now_iso(), "seeds": seed_values, "per_seed": per_seed,
              "metrics": summary, "summary_markdown": summary["summary_markdown"]}
    if write:
        out = Path("study/results")
        out.mkdir(parents=True, exist_ok=True)
        write_json(out / "study.json", report)
        (out / "study.md").write_text(
            "# Part A study\n\nGenerated: " + report["generated_at"] + "\n\n"
            + summary["summary_markdown"] + "\n", encoding="utf-8")
    return report


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--seeds", type=int, default=3)
    args = ap.parse_args()
    r = run_study(seeds=args.seeds)
    print(json_dumps(r["metrics"]))
