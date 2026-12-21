# Part 1 — Research summary

Verified on **2026-12-12**. Every claim below has a link. Where a source is a blog,
a vendor page, or a community reproduction, it says so. Numbers are repeated only
with the model, benchmark, and paper revision.

## 1. The RLM paper and its revisions

- Zhang, Kraska, Khattab, *Recursive Language Models*, arXiv:2512.24601.
  - v1 submitted 31 Dec 2025; v2 28 Jan 2026; **v3 (latest) 11 May 2026**.
  - Abstract (v3): RLMs process inputs up to two orders of magnitude beyond context
    windows; on GPT-5 the paper reports a median gain of **26% vs compaction, 130%
    vs CodeAct with sub-calls, and 13% vs Claude Code** across four long-context
    tasks, at comparable cost. RLM-Qwen3-8B beats Qwen3-8B by **28.3%** on average.
  - Source: <https://arxiv.org/abs/2512.24601> (version history on that page).
- What changed between versions (from arXiv history, the paper HTML, and the
  rlm.md summary): v3 adds model-dependent depth results and a CodeAct+BM25
  retrieval-first baseline. Reported v3 Table 1 numbers: BrowseComp-Plus (1K docs,
  6M–11M tokens) **51.0 for CodeAct+BM25 vs 91.3 for RLM(GPT-5)**; OOLONG-Pairs
  **24.7 vs 58.0**. With GPT-5, OOLONG-Pairs rises from 58.0 at depth 1 to 76.0 at
  depth 3; with Qwen3-Coder-480B, CodeQA falls from 56.0 to 44.0 over the same
  range. I did not re-run these numbers (no access to the exact prompts/versions);
  they are **as reported**, not reproduced here.
- Blog by the first author, 15 Oct 2025: on OOLONG `trec_coarse` at 132k tokens,
  RLM(GPT-5-mini) beat GPT-5 by more than 34 points (~114%) and was roughly as
  cheap per query at the median. <https://alexzhang13.github.io/blog/2025/rlm/>
- Follow-up essay by the first author, 20 Jul 2026, reports RL training of an RLM
  on short tasks generalising to 8–32× longer tasks, with ~10× eval lift vs
  training the base transformer. <https://alexzhang13.github.io/blog/2026/harness/>

## 2. Reproductions and where RLM loses

- Wang, *Think, But Don't Overthink: Reproducing Recursive Language Models*,
  arXiv:2603.02615 (2026), code <https://github.com/drbillwang/rlm-reproduction>.
  - DeepSeek v3.2 and Kimi K2; S-NIAH and OOLONG.
  - Base models score 100% on S-NIAH; RLM depth 1 scores 85%/90%, depth 2 70%/90%.
  - OOLONG: base 0.0%/86.6%; depth 1 42.1%/60.0%; depth 2 33.7%/55.0%.
  - Latency in one measured task rose from 3.6 s to 344.5 s at depth 2.
  - Conclusion: deeper recursion can “overthink”; recursive scaffolding can hurt on
    simple retrieval. Not peer-reviewed in this pass; treat as a strong warning.
- Community negative reproduction on Hugging Face (Rickesh/rlm-oolong-reproduction):
  Claude Haiku 4.5 direct scored 0.428 vs 0.269 wrapped as an RLM on OOLONG-131k
  (n=27/32, official harness). The author then found a deterministic decomposition
  that let a 4B model answer a 957k-character task where the recursive harness failed.
  <https://huggingface.co/datasets/Rickesh/rlm-oolong-reproduction>
  This is a community artifact, not peer-reviewed.
- rlm.md blog, *RLM vs RAG* (Feb 2026, updated Oct 2026):
  <https://rlm.md/blog/rlm-vs-rag-retrieval-augmented-generation.html>. It argues
  RAG wins lookup-shaped work, RLM wins completeness/aggregation work, and hybrid
  is the likely enterprise pattern. It repeats the v3 numbers above. This is an
  explainer site, not a peer-reviewed source; I used it for framing, not as evidence.

## 3. Implementation comparison (verified 2026-12-12)

| Implementation | Sandbox | Async | Depth control | Budgets | Observability | License | Maturity |
|---|---|---|---|---|---|---|---|
| `rlms` 0.1.4 (MIT OASYS) | `local` (default, in-process), `ipython`, `docker`, `modal`, `prime` (beta), `daytona`, `e2b` | Batch sub-calls; Docker REPL supports parallel batched calls bounded by `max_concurrent_subcalls` | `max_depth`; `rlm_query` / `rlm_query_batched`; at depth limit falls back to a plain LM call | Cost/time limits described in docs, plus max depth and concurrency | `RLMLogger`, JSONL trajectories, bundled visualiser | MIT | Beta (0.1.x); docs explicitly WIP |
| `dspy.RLM` (DSPy 3.5) | `PythonInterpreter` (Deno + Pyodide WASM) by default; `LocalInterpreter` is a separate process but not a security sandbox | `aforward` async; batched sub-calls | **One level only** (`llm_query`, `llm_query_batched`); no `rlm_query`, no depth setting | `max_iters` (20), `max_llm_calls` (50), `max_output_chars` (10k) | Trajectory on the prediction; host tools bypass sandbox restrictions | MIT (DSPy) | Stable module, young RLM API |
| `fleet-rlm` 0.15.0 | Daytona v2 sandboxes; one resident root sandbox per session, disposable child sandboxes | FastAPI + SSE, typed runtime events | One native child RLM level; root batching | Shared call budget (50), iterations (20), depth (4), output chars (10k), execution timeout (120 s) | SSE reasoning/code/stdout, MLflow optional | Not verified in this pass | 0.15.0, 28 Nov 2026; production-oriented |
| `predict-rlm` 0.13.4 | Deno + Pyodide/WASM by default (JSPI); Docker runtime in the Avalanche integration | Native async sub-calls in the WASM sandbox | Sub-LM calls via `predict()`; no true child REPL recursion documented | `max_iterations` (30), `max_llm_calls` (50), output chars (50k), per-call timeouts | Structured trace, DSPy predictions | MIT | 0.13.4, 2 Dec 2026; active |
| Prime Intellect `RLMEnv` (`verifiers`) | Prime sandboxes / Docker / subprocess runtimes | Asynchronous RL rollouts | Research harness; follow the env's current config | Env-level | Traces in `verifiers` / prime-rl | Not verified in this pass | Experimental, WIP per Prime blog |
| **Atlas-RLM 0.1.0** (this repo) | Docker hardened for deployment (no network, read-only root, caps dropped); dev default is the subprocess backend, which is refused in production; gVisor/Firecracker documented as a drop-in | Threaded batched sub-calls with a concurrency cap | `max_depth` with sub-RLM recursion only when `doc_ids` are supplied; default 1 | Iterations, sub-calls, tokens, USD, wall clock; partial result on stop | JSONL trajectory + optional OTLP; local viewer; per-step cost | Apache-2.0 | New; demo + tests, not battle-tested |

Notes:
- `rlms` requires Python ≥3.11 and moved its answer protocol between 0.1.x releases
  (the README now uses an `answer` dict with `ready`). Pin the version and read the
  release notes. The project’s docs are marked WIP, so verify every API against
  `pip show rlms` before running an adapter.
- `dspy.RLM`’s default `PythonInterpreter` is a WASM sandbox. `LocalInterpreter`
  gives process separation but **not** a security boundary; DSPy says so itself.
- Fleet and predict-rlm were verified from their README/docs pages, not from source
  audits. License and enforcement details need a source check before adoption.

## 4. Enterprise RAG failure literature

- Barnett et al., *Seven Failure Points When Engineering a RAG System*,
  arXiv:2401.05856, 11 Jan 2024 (CAIN 2024). The seven points: missing content,
  missed top-ranked documents, not in context (consolidation), not extracted,
  wrong format, incorrect specificity, incomplete. The paper also notes that
  validation is only feasible in operation and that automated checks can be more
  pessimistic than human review.
- Leung et al., *Classifying and Addressing the Diversity of Errors in RAG Systems*,
  EACL 2026, arXiv:2510.13975. Sixteen error types grouped by pipeline stage
  (chunking, retrieval, reranking, generation), with an auto-evaluation method.
- Garani, *A Systematic Taxonomy of Failure Modes in RAG Systems*, TrustNLP 2026,
  ACL Anthology 2026.trustnlp-main.27. Thirty-three failure modes across seven
  stages; 12 have no dedicated peer-reviewed empirical evidence, including all
  eight agentic modes. This is the widest current map and a useful antidote to
  single-number claims.
- Vendor reports frequently claim “70–80% of RAG projects fail”. I could not trace
  that number to a primary, methodologically documented study. **Treat it as an
  unverified vendor claim.** The academic papers above give failure modes, not a
  project failure rate.

## 5. What is actually established, and what is not

Established with reasonable evidence:
1. Retrieval quality is a hard ceiling. If the needed passage is not retrieved,
   generation cannot recover it (Barnett; all later taxonomies).
2. RAG has no completeness guarantee: top-k is a selection, not a certificate.
3. RLM-style code over structure can enumerate and aggregate exactly, and the
   paper’s reported gains are largest on O(n) and O(n²) tasks (OOLONG-Pairs,
   BrowseComp-Plus).
4. Recursion depth is not a free dial. Independent reproduction shows degradation
   on simple tasks and heavy latency/cost growth at depth 2.
5. Model choice matters. The paper’s own v3 shows depth helps GPT-5 on OOLONG-Pairs
   and hurts Qwen3-Coder-480B on CodeQA. This is why this repo ships a capability
   gate rather than assuming RLM mode is always on.

Not established:
- That RLM replaces RAG. The evidence supports routing and hybrid use.
- That a specific enterprise will see the paper’s percentages. Corpus, prompts,
  parser, chunking, and model version all move the result.
- That self-hosted open models can run RLM scaffolding as reliably as frontier
  models. The negative reproductions say otherwise for some models.
- Any vendor “failure rate” statistic without a named dataset and method.

## 6. Open questions

1. What is the cost/latency break-even between tuned hybrid RAG and RLM on a real
   enterprise corpus, per task class?
2. Can a small router learned from logged decisions beat the rule router without
   hiding recall failures?
3. How much of RLM’s gain survives a structure-aware parser on PDFs with tables,
   footnotes, and amendments?
4. Which sandbox (gVisor, Firecracker, Kata, managed) gives the best latency per
   dollar at 10k concurrent short REPL steps?
5. Can a coverage ledger be made verifiable against a source manifest without
   trusting the connector?
6. Does post-training for recursion transfer across corpora, or only across task
   shapes? The 2026 harness post suggests the latter is promising.

## 7. Repository honesty notes

- The offline backend is a **scripted reference policy**, not an LLM. Results from
  it measure the harness and corpus, not model intelligence.
- The public-benchmark reproduction in Part C is a small-scale harness, not a
  claim to have reproduced the paper’s full tables. See `docs/08-benchmark-report.md`.
- The “lost in the middle” effect is cited from published work; this repo does not
  claim to measure it without a real model. The demo study does measure retrieval
  coverage, aggregation visibility, version choice, ACL leakage, and chunking.
