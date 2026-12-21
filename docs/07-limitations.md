# Known limitations and next steps

## Limitations of this repository

1. **Offline backend is not a model.** `ATLAS_MODEL_BACKEND=mock` uses a scripted
   reference policy. It exercises the harness, sandbox, budgets, ledger and router.
   It does not measure LLM reasoning quality. Real numbers require an OpenAI-compatible
   endpoint and a gate run.
2. **SQLite and in-process jobs.** Fine for the demo; not for multi-worker
   production. The interfaces are small, but the adapters are not written.
3. **Subprocess sandbox is dev-only.** It is refused when `ATLAS_ENV=production`.
   Docker is the default product path; gVisor/Firecracker are documented, not wired.
4. **File-mailbox RPC latency.** At high document counts, the per-call file polling
   becomes a bottleneck. Replace with a scoped socket/RPC and mTLS.
5. **No real embedding model.** “Dense-lite” is a hashed bag-of-words cosine. It is
   honest about being weak. Swap in a real embedding store for production.
6. **PDF/DOCX parsing is not included.** The parser handles markdown-like structure
   with offsets. Production needs Docling/Unstructured plus table and clause
   extraction, with the same offset contract.
7. **OIDC is a stub.** Dev header auth is the demo path; production must validate
   JWTs and map groups to entitlements.
8. **No tenant isolation enforcement.** The user table has a tenant field; document
   rows do not. Do not run multiple tenants on one database until this is added.
9. **Checkpoint/resume is partial.** Runs persist a trajectory at the end, and the
   sub-call cache survives; REPL state is not checkpointed mid-run.
10. **High-stakes mode is simple.** It runs twice and reports agreement; it does not
    do calibrated confidence or a full disagreement taxonomy.
11. **Benchmark reproduction is small-scale.** The harness includes S-NIAH/OOLONG-style
    synthetic tasks and a BrowseComp-Plus-style multi-document task, but it does not
    reproduce the paper’s full tables or use the official scorers.
12. **Prompt injection is only tested against the policy and scripted backend.**
    Re-test with the real model. A model can comply with an injection even when the
    sandbox blocks the action.
13. **No Prometheus exporter by default.** The JSONL trajectory and optional OTLP
    path exist; a scrape endpoint is a small adapter.
14. **Cost prices are placeholders.** Replace `ModelPrices` with contracted prices;
    otherwise dollar numbers are wrong.
15. **`make` is not available on every Windows shell.** Use
    `python -m atlas.cli demo`; the Makefile targets are thin wrappers.
16. **The Docker/Compose path was not executed here.** Docker was unavailable, so
    the image builds, socket proxy and host-path mapping are statically checked and
    unit-tested, not smoke-tested. Compose is Linux/macOS only. The Helm chart has
    no sandbox runtime and is not deployable as-is.

## Known failure modes

- **Runaway loops:** repeated-code detector stops after 3 identical cells; wall clock
  and iteration caps are hard. Partial result is returned.
- **Heavy-tail cost:** a single sub-call can be large. Per-call max tokens and a hard
  run budget cap it; p99 must be monitored per tenant.
- **Code errors in the REPL:** the root sees the error and can retry; after the
  iteration cap the run is partial. Errors are in the trajectory.
- **Sandbox escape attempts:** policy blocks imports, dunders, `open`, `eval`,
  `exec`; Docker blocks network and filesystem. Kernel exploits remain possible.
- **Inconsistent sub-call outputs:** claims are checked against cited spans; the
  verifier can use a second model; high-stakes mode runs twice and reports
  disagreement.
- **Nondeterminism:** model calls are nondeterministic; the cache is keyed by
  content and prompt. Reproducing a run requires pinned models, prompts and cache.
- **Model regression after upgrade:** the gate key includes the prompt hash and
  model id; a failed gate locks RLM and routes to RAG with a reason.

## Next steps (ordered by value)

1. Add a Postgres + pgvector adapter and a Redis/Temporal worker.
2. Add a real embedding model and a cross-encoder reranker.
3. Wire OIDC, row-level security, and tenant columns.
4. Add gVisor/Kata runtime class to the Helm chart and test escape suites.
5. Add a PDF/DOCX connector with table and clause extraction.
6. Add the trained/looked-up router from logged decisions, with a holdout set.
7. Add incremental re-runs: only changed document hashes for recurring audits.
8. Add a persistent knowledge map from prior runs to speed scoping.
9. Add an MCP server exposing `ask`, `estimate`, `run_status`, and `coverage`.
10. Add cross-lingual retrieval and jurisdiction-aware filtering.
11. Reproduce S-NIAH/OOLONG/BrowseComp-Plus with official scorers and a real model.
12. Post-train a small RLM on the repo’s trajectories, then pass it through the gate.

## What would change our conclusions

- A well-run study showing RLM loses to tuned hybrid RAG on exhaustive enterprise
  tasks at equal cost.
- A model that writes reliable recursive code without a strong root, making the gate
  unnecessary.
- A retrieval method with a real completeness guarantee (not top-k).
- A sandbox with negligible latency and strong multi-tenant isolation, removing the
  main operational objection to RLM.
