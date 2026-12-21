"""Atlas-RLM command line. `python -m atlas.cli demo` is the entry point."""
from __future__ import annotations

import argparse
import html
import json
import os
import sys
import time
from pathlib import Path
from typing import Any

from atlas.config import CONFIG
from atlas.corpus.store import Store
from atlas.demo.seed import load_truth, seed
from atlas.router.gate import run_gate
from atlas.service import AtlasService
from atlas.util import json_dumps, now_iso, write_json

DATA = Path("data")
TRUTH = DATA / "ground_truth.json"


def _store(reset: bool = False, seed_value: int = 7, quiet: bool = False) -> tuple[Store, dict[str, Any]]:
    CONFIG.ensure_dirs()
    if reset or not Path(CONFIG.db_path).exists():
        if not quiet:
            print(f"[seed] generating corpus seed={seed_value} -> {CONFIG.db_path}")
        bundle = seed(CONFIG.db_path, str(TRUTH), reset=True, seed=seed_value)
        truth = bundle.truth
    else:
        truth = load_truth(str(TRUTH))
    return Store(CONFIG.db_path), truth


def _run_demo_packs(service: AtlasService, truth: dict[str, Any]) -> list[dict[str, Any]]:
    tasks = [t for t in truth["tasks"] if t["task_id"] in {"D1", "D2", "D3", "D4"}]
    results = []
    for task in tasks:
        print(f"[demo] {task['task_id']} {task['kind']}: {task['question'][:70]}...")
        start = time.time()
        result = service.ask(task["question"], task["user"], kind=task["kind"],
                             scope=task.get("scope"), params=task.get("params"),
                             force_route="rlm", approved=True)
        result["task_id"] = task["task_id"]
        result["wall_seconds"] = round(time.time() - start, 2)
        results.append(result)
        cov = result.get("coverage", {})
        print(f"       status={result.get('status')} docs={cov.get('examined_docs')}/"
              f"{cov.get('manifest_docs')} claims={result.get('evidence', {}).get('total')} "
              f"cost=${result.get('budget', {}).get('cost_usd', 0):.4f} "
              f"time={result['wall_seconds']}s")
    return results


def _write_report(results: list[dict[str, Any]], gate: Any, truth: dict[str, Any],
                  study: dict[str, Any] | None = None) -> None:
    path = DATA / "demo_results.json"
    write_json(path, {"generated_at": now_iso(), "gate": gate.to_dict(), "results": results,
                      "study": study})
    lines = ["# Atlas-RLM demo report", "", f"Generated: {now_iso()}", "",
             f"Corpus: {truth.get('documents')} rows, {truth.get('unique_documents')} unique documents.",
             f"Backend: {results[0]['model']['backend'] if results else 'n/a'} "
             f"(mock={results[0]['model'].get('mock') if results else 'n/a'})", "",
             "## Capability gate", "", gate.reason, "",
             "## Demo packs", "",
             "| Pack | Kind | Status | Docs examined | Claim support | Cost USD | Seconds |",
             "|---|---|---|---|---|---:|---:|"]
    for r in results:
        cov = r.get("coverage", {})
        ev = r.get("evidence", {})
        lines.append(f"| {r.get('task_id')} | {r.get('kind')} | {r.get('status')} | "
                     f"{cov.get('examined_docs')}/{cov.get('manifest_docs')} | "
                     f"{ev.get('supported')}/{ev.get('total')} | "
                     f"{r.get('budget', {}).get('cost_usd', 0):.4f} | {r.get('wall_seconds')} |")
    costs = sorted(r.get("budget", {}).get("cost_usd", 0.0) for r in results)
    times = sorted(r.get("wall_seconds", 0.0) for r in results)
    def pct(vals, p):
        if not vals:
            return 0.0
        return vals[min(len(vals) - 1, int(round((len(vals) - 1) * p)))]
    lines += ["", "## Cost and latency (n=4)", "",
              f"Cost USD p50={pct(costs, .5):.4f} p95={pct(costs, .95):.4f} p99={pct(costs, .99):.4f}. "
              f"Latency s p50={pct(times, .5):.2f} p95={pct(times, .95):.2f} p99={pct(times, .99):.2f}.",
              "Cost is zero because the mock backend has no priced calls. With n=4, p95/p99 are "
              "the max, not a tail estimate. Use production telemetry for real percentiles.", ""]
    lines += ["", "## Answers", ""]
    for r in results:
        lines += [f"### {r.get('task_id')} — {r.get('kind')}", "",
                  r["answer"]["content"][:1500], "",
                  f"Coverage complete: {r['coverage'].get('complete')}. "
                  f"Missing docs: {len(r['coverage'].get('missing_docs', []))}.", ""]
    if study:
        lines += ["## Study (Part A)", "", study.get("summary_markdown", "")]

    md = "\n".join(lines)
    (DATA / "demo_report.md").write_text(md, encoding="utf-8")

    rows = "".join(
        f"<tr><td>{html.escape(str(r.get('task_id')))}</td><td>{html.escape(str(r.get('kind')))}</td>"
        f"<td>{html.escape(str(r.get('status')))}</td>"
        f"<td>{r['coverage'].get('examined_docs')}/{r['coverage'].get('manifest_docs')}</td>"
        f"<td>{r['evidence'].get('supported')}/{r['evidence'].get('total')}</td>"
        f"<td>${r.get('budget', {}).get('cost_usd', 0):.4f}</td>"
        f"<td>{r.get('wall_seconds')}s</td></tr>" for r in results)
    answers = "".join(
        f"<details><summary>{html.escape(str(r.get('task_id')))} — "
        f"{html.escape(r['question'][:100])}</summary><pre>{html.escape(r['answer']['content'])}</pre>"
        f"<p>Coverage: {r['coverage'].get('examined_docs')}/{r['coverage'].get('manifest_docs')} docs; "
        f"support: {r['evidence'].get('supported')}/{r['evidence'].get('total')}.</p>"
        f"<p>Notes: {html.escape(str(r['answer'].get('notes', '')))}</p></details>" for r in results)
    page = f"""<!doctype html><html><head><meta charset="utf-8"><title>Atlas-RLM demo</title>
<style>body{{font-family:system-ui,sans-serif;max-width:1100px;margin:2rem auto;padding:0 1rem}}
table{{border-collapse:collapse}}td,th{{border:1px solid #ccc;padding:.35rem .6rem}}
pre{{background:#f5f5f5;padding:1rem;white-space:pre-wrap}}</style></head><body>
<h1>Atlas-RLM demo report</h1><p>Generated {html.escape(now_iso())}. Backend:
{html.escape(str(results[0]['model']['backend']) if results else 'n/a')}.</p>
<h2>Capability gate</h2><p>{html.escape(gate.reason)}</p>
<h2>Demo packs</h2><table><tr><th>Pack</th><th>Kind</th><th>Status</th><th>Docs</th>
<th>Support</th><th>Cost</th><th>Time</th></tr>{rows}</table>
<h2>Answers</h2>{answers}</body></html>"""
    (DATA / "demo_report.html").write_text(page, encoding="utf-8")


def cmd_demo(args: argparse.Namespace) -> int:
    store, truth = _store(reset=True, seed_value=args.seed)
    service = AtlasService(store)
    print("[gate] running calibration suite (this unlocks RLM mode)")
    gate = run_gate(store, truth)
    print(f"[gate] {gate.reason}")
    results = _run_demo_packs(service, truth)
    study = None
    if not args.no_study:
        from study.run_study import run_study
        print("[study] running RAG vs RLM experiments")
        study = run_study(seeds=args.study_seeds, write=True)
    _write_report(results, gate, truth, study)
    print(f"\n[done] report: {DATA / 'demo_report.html'}")
    print("[done] run JSON: data/demo_results.json")
    print("[done] start the UI: python -m uvicorn atlas.api.app:app --host 127.0.0.1 --port 8080")
    if gate.mock:
        print("[note] mock backend: numbers measure the harness and sandbox, not model quality.")
    return 0


def cmd_seed(args: argparse.Namespace) -> int:
    store, truth = _store(reset=args.reset, seed_value=args.seed)
    print(json_dumps(store.count()))
    print(f"truth: {TRUTH}")
    return 0


def cmd_gate(args: argparse.Namespace) -> int:
    store, truth = _store()
    gate = run_gate(store, truth)
    print(gate.reason)
    print(json_dumps(gate.to_dict()))
    return 0 if gate.passed else 2


def cmd_ask(args: argparse.Namespace) -> int:
    store, _ = _store()
    service = AtlasService(store)
    if args.estimate:
        print(json_dumps(service.estimate(args.question, kind=args.kind)))
        return 0
    result = service.ask(args.question, args.user, kind=args.kind, scope=None,
                         force_route=args.route, approved=not args.require_approval,
                         high_stakes=args.high_stakes)
    print(result["answer"]["content"] if result.get("answer") else json_dumps(result))
    print(f"\nroute={result.get('route')} status={result.get('status')} "
          f"cost=${result.get('budget', {}).get('cost_usd', 0):.4f} "
          f"coverage={result.get('coverage', {}).get('doc_coverage')}")
    return 0


def cmd_verify(args: argparse.Namespace) -> int:
    from atlas.verify import verify_all
    return verify_all()


def cmd_study(args: argparse.Namespace) -> int:
    from study.run_study import run_study
    report = run_study(seeds=args.seeds, write=True)
    print(report.get("summary_markdown", ""))
    return 0


def cmd_bench(args: argparse.Namespace) -> int:
    from eval.benchmarks import run_probes
    report = run_probes(seeds=[1, 2, 3], write=True)
    print(json.dumps(report, indent=1))
    return 0


def cmd_serve(args: argparse.Namespace) -> int:
    import uvicorn
    uvicorn.run("atlas.api.app:app", host="127.0.0.1", port=args.port, reload=False)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="atlas", description="Atlas-RLM platform")
    sub = parser.add_subparsers(dest="cmd", required=True)

    p = sub.add_parser("demo", help="seed, gate, run all demo packs, write report")
    p.add_argument("--seed", type=int, default=7)
    p.add_argument("--study-seeds", type=int, default=3)
    p.add_argument("--no-study", action="store_true")
    p.set_defaults(fn=cmd_demo)

    p = sub.add_parser("seed", help="build the demo corpus")
    p.add_argument("--reset", action="store_true")
    p.add_argument("--seed", type=int, default=7)
    p.set_defaults(fn=cmd_seed)

    p = sub.add_parser("gate", help="run the model capability gate")
    p.set_defaults(fn=cmd_gate)

    p = sub.add_parser("ask", help="ask one question")
    p.add_argument("question")
    p.add_argument("--user", default="auditor")
    p.add_argument("--kind", default=None)
    p.add_argument("--route", default=None)
    p.add_argument("--estimate", action="store_true")
    p.add_argument("--require-approval", action="store_true")
    p.add_argument("--high-stakes", action="store_true")
    p.set_defaults(fn=cmd_ask)

    p = sub.add_parser("study", help="run the RAG vs RLM study")
    p.add_argument("--seeds", type=int, default=3)
    p.set_defaults(fn=cmd_study)

    p = sub.add_parser("verify", help="run the verification checklist")
    p.set_defaults(fn=cmd_verify)

    p = sub.add_parser("bench", help="run S-NIAH/OOLONG-style probes")
    p.set_defaults(fn=cmd_bench)

    p = sub.add_parser("serve", help="serve the API and UI")
    p.add_argument("--port", type=int, default=8080)
    p.set_defaults(fn=cmd_serve)

    args = parser.parse_args(argv)
    return int(args.fn(args))


if __name__ == "__main__":
    sys.exit(main())
