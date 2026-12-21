# Atlas-RLM

An entitlement-aware **Recursive Language Model** platform with an honest task
router, a hybrid RAG path, a hardened sandbox, coverage evidence, hard budgets, and
a reproducible study of where RAG fails and where RLM does not help.

This is a working reference implementation, not a benchmark victory lap. The
offline mode is a deterministic scripted policy, not a language model. Real
model-quality claims require a real backend and a gate run.

## What it does

- **Corpus access layer**: document versions, structure-aware parsing, incremental
  connectors, and a `CorpusHandle` that checks the calling user’s entitlements on
  **every** call.
- **RLM engine**: a persistent sandboxed Python REPL, recursive sub-calls, tiered
  models, and hard limits on iterations, sub-calls, tokens, dollars, and wall clock.
- **Sandbox**: hardened Docker for deployment (no network, read-only root, caps
  dropped) and a dev-only subprocess backend for CI. No in-process execution in the product
  path.
- **Router**: lookup → RAG; multi-hop → hybrid; aggregation/audit → RLM, but only if
  the model passes a **capability gate**.
- **Evidence**: every claim cites document id, version and offsets. A coverage
  ledger reconciles examined documents against the manifest and lists what was
  skipped.
- **Governance**: per-run cost, audit log, PII redaction, pre-flight estimate,
  approval gate, optional self-consistency mode.
- **API/UI/jobs**: async jobs, SSE progress, cancellation, run replay and diff.

## Quickstart (no API key, ~1 minute)

Requires Python 3.11+.

```bash
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps

python -m atlas.cli demo
```

`demo` seeds 206 documents, runs the capability gate, executes all four demo packs,
runs the three-seed study, and writes:

- `data/demo_report.html` — populated report you can open in a browser
- `data/demo_results.json` — full answers, evidence, coverage, cost, trajectory
- `study/results/study.md` — Part A study table
- `data/ground_truth.json` — seeded truth

Then start the UI:

```bash
python -m uvicorn atlas.api.app:app --host 127.0.0.1 --port 8080
```

Open <http://127.0.0.1:8080>. Select a demo pack, press **Estimate**, then **Run**.
The result shows answer, evidence, coverage, cost and a step-by-step trajectory.

On Linux/macOS, `make demo`, `make api`, `make test`, `make study`, `make verify`
are thin wrappers. `make` is not installed in every Windows shell; use the `python
-m atlas.cli ...` commands there.

## Use a real model

The platform speaks the OpenAI chat-completions protocol, so it works with vLLM,
LiteLLM, or a cloud gateway.

```bash
export ATLAS_MODEL_BACKEND=openai
export ATLAS_OPENAI_BASE_URL=http://127.0.0.1:8000/v1
export ATLAS_OPENAI_API_KEY=...
export ATLAS_ROOT_MODEL=your-strong-model
export ATLAS_SUB_MODEL=your-cheap-model
python -m atlas.cli seed --reset
python -m atlas.cli gate          # REQUIRED before RLM mode unlocks
python -m atlas.cli ask "Compare indemnification caps across all contracts." --user auditor
```

The router downgrades RLM/hybrid to RAG when the gate is missing or failed, and it
says why in the response. This is deliberate.

## API

```bash
curl -s localhost:8080/health
curl -s -X POST localhost:8080/api/estimate \
  -H 'content-type: application/json' \
  -d '{"question":"Count all errors by service"}'
curl -s -X POST localhost:8080/api/jobs \
  -H 'content-type: application/json' \
  -d '{"question":"List all contracts missing a termination clause","user":"auditor","kind":"contract_review","force_route":"rlm"}'
curl -s localhost:8080/api/jobs/<job_id>
curl -N localhost:8080/api/jobs/<job_id>/events   # SSE
curl -s localhost:8080/api/runs
curl -s localhost:8080/api/runs/<a>/diff/<b>
curl -s localhost:8080/api/audit?limit=20
curl -s localhost:8080/metrics
```

Dev auth uses the `X-User` header (default `auditor`). `ATLAS_AUTH_MODE=oidc` is
stubbed and refuses to run until real JWT validation is added. See
`docs/04-security.md`.

## What the harness measured

Three seeds, 206 documents, 312,566 characters (~78k tokens). Mock/scripted backend,
so these are **harness and structure** results, not model-quality results.

| Finding | RAG | RLM |
|---|---|---|
| Recall of missing-clause docs @10 | 33.3% | 100% (coverage) |
| Sees **all** relevant @10 | 0% | 100% |
| Errors visible for counting @10 | 55.8% | 100% exact |
| Lookup top-1 | 100% | 100% |
| Stale versions in top-5 | 60% | 0% (active scope) |
| Late-filter ACL leak | 34.7% | 0% (pre-filtered) |
| Table answer | chunk split | 100% |
| Wall time (100-doc audit) | 0.38 s lookup | ~4.5 s |

Conclusions:
1. **RAG wins lookup.** The router keeps it there.
2. **RAG cannot certify completeness.** Top-k is a sample, not a certificate.
3. **RLM fixes counting and coverage** at higher latency and cost, and introduces a
   code-execution attack surface.
4. **Several enterprise problems are not solved by RLM**: permission sync, bad ACL
   metadata, OCR errors, duplicates, conflicting authorities.
5. **Deeper recursion is not a free dial.** Published reproductions show depth 2 can
   reduce accuracy and inflate latency; default depth is 1, tuned per model.

Full method, numbers, confidence intervals and deviations:
`docs/08-benchmark-report.md`. Research summary with dates and links:
`docs/01-research.md`.

## Verification checklist

```bash
# 1. ACL: user A must never see user B's documents through any path
python -m pytest tests/test_acl.py -q
python -m atlas.cli verify        # includes direct handle + retrieval checks

# 2. Sandbox limits and escape attempts
python -m pytest tests/test_sandbox.py tests/test_injection.py -q

# 3. Budget caps and partial results
python -m pytest tests/test_budget.py -q

# 4. Router and capability gate
python -m pytest tests/test_router.py tests/test_gate.py -q
python -m atlas.cli gate

# 5. Coverage ledger and evidence
python -m pytest tests/test_ledger.py -q

# Everything, including the API job path
python -m pytest -q
python -m atlas.cli verify
```

All eight `atlas.cli verify` checks pass on the demo corpus: ACL direct, ACL
pre-filter, sandbox limits, budget stop, router, gate block, coverage/evidence,
audit.

## Repository layout

```
atlas/
  api/            FastAPI app, jobs/SSE, static UI
  corpus/         store, parser, retriever, CorpusHandle, connectors
  demo/           seeded corpus loader
  evidence/       coverage ledger, claim verifier
  governance/     PII redaction
  llm/            OpenAI-compatible client, offline mock, registry
  observability/  optional OTLP tracer
  rag/            BM25 + dense-lite + rerank baseline
  rlm/            budgets, engine, answer protocol, prompts, scripted policy, cache
  router/         classifier, gate, router
  sandbox/        Docker/subprocess backends, policy, runner, mailbox
  service.py      orchestration, escalation, fallback, consensus
  verify.py       runnable checklist
eval/             corpus generator, public-style probes
study/            three-seed part A study
tests/            ACL, sandbox, injection, budget, router, gate, ledger, API
docs/             research, brief, architecture, security, runbook, scaling, limits
deploy/           sandbox image, Helm chart
```

## Design notes

- **Why a file mailbox?** It works with `--network none`, on Windows, and inside
  Docker without opening a port. Every corpus call is authorised on the host by the
  user’s groups at call time.
- **Why depth 1?** The paper’s own v3 and an independent reproduction show
  model-dependent degradation. Depth is a tuned setting, not a quality dial.
- **Why a gate?** RLM scaffolding can underperform a plain model or RAG for weaker
  open models. A model unlocks RLM only after beating the RAG baseline by a margin.
- **Why report partial results?** A hard budget that silently returns a confident
  answer is worse than a labelled partial answer with a coverage ledger.

## Deployment

- Demo (Linux or macOS, Docker Engine or Docker Desktop):
  ```bash
  export ATLAS_HOST_DATA_DIR="$(pwd)/data"
  export ATLAS_UID="$(id -u)" ATLAS_GID="$(id -g)"
  mkdir -p "$ATLAS_HOST_DATA_DIR"
  docker info >/dev/null 2>&1 || { echo 'Docker is not reachable'; exit 1; }
  docker compose config --quiet
  docker compose up --build
  ```
  Open `http://127.0.0.1:8080`. The API uses a restricted Docker socket proxy, not
  the raw socket. `ATLAS_HOST_DATA_DIR` must be an absolute host path: the host
  daemon resolves the sandbox bind mount, so a container path such as `/app/data`
  will not work. The API refuses to start if the Docker sandbox is selected but no
  Docker API answers.
- Windows: use WSL2 for this Compose path. A native Windows Docker Desktop host does
  not accept the Linux host path used for the sandbox bind mount. The bare-metal
  `python -m atlas.cli demo` path uses the subprocess backend and is not a container
  isolation boundary.
- Kubernetes: `deploy/helm/atlas-rlm` is a manifest skeleton, not a working sandbox
  deployment. A normal pod has no Docker daemon, so the default Docker backend
  cannot start. Add a real sandbox runtime adapter (gVisor/Kata/Firecracker) before
  you deploy it. See `docs/06-scaling.md`.
- Production must set `ATLAS_ENV=production` and `ATLAS_SANDBOX_BACKEND=docker`;
  the subprocess backend refuses to start in production. Do not use Compose as the
  production control plane.

## Version pins and things to verify

- Python ≥3.11. Tested here on 3.12.7.
- `pydantic==2.13.4`, `httpx==0.28.1`, `fastapi==0.115.6`, `uvicorn==0.34.0`,
  `PyYAML==6.0.3`, `pytest==9.1.1`.
- Optional research adapters, not runtime dependencies:
  - `rlms==0.1.4` (PyPI, 6 Dec 2026; docs marked WIP; MIT). Check
    `pip index versions rlms` and the repo API before writing an adapter.
  - DSPy 3.5.0 for `dspy.RLM`; its default sandbox is Deno + Pyodide WASM.
- The platform does not pin or call `rlms`/DSPy. The comparison table in
  `docs/01-research.md` is dated 2026-12-12.
- Verify benchmark numbers before quoting: the study is synthetic, small, and
  scripted-policy based.

## Known limitations

See `docs/07-limitations.md`. The short list: SQLite/in-process jobs, no real
embedding model, no PDF/DOCX parser, OIDC stub, no tenant enforcement in the demo,
no mid-run checkpoint, scripted offline policy, and no reproduction of full public
benchmarks.

## License

Apache-2.0. See `LICENSE`.
#   A t l a s - R L M  
 