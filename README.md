# Atlas-RLM

**An entitlement-aware Recursive Language Model (RLM) platform with a hybrid RAG
router.**

Atlas-RLM is a reference implementation for routing questions to retrieval-augmented
generation (RAG), hybrid retrieval, or recursive language model (RLM) workflows.
It combines per-call document authorization, a sandboxed execution path, evidence
validation, coverage tracking, and hard run budgets.

> **Project status:** This is a research and demonstration project, not a
> production-ready service. Its offline backend is a deterministic scripted policy,
> not a language model. Benchmark results from that backend measure the harness and
> synthetic corpus, not model quality.

## Highlights

- **Task-aware routing:** Use RAG for focused lookups, hybrid retrieval for
  multi-document questions, and gated RLM execution for aggregation or exhaustive
  review.
- **Authorization at access time:** The corpus handle checks the caller's
  entitlements on every operation; retrieval filters access before scoring.
- **Controlled execution:** RLM code runs in a sandbox. The Docker backend disables
  network access and applies filesystem and process restrictions; the subprocess
  backend is for local development and tests only.
- **Evidence and coverage:** Answers include verifiable citations, examined-document
  coverage, and explicit partial-result status when a run stops early.
- **Resource limits:** Runs enforce iteration, sub-call, token, cost, and wall-clock
  budgets.
- **Operational visibility:** Persisted run details, audit events, job progress,
  cancellation, and optional OpenTelemetry tracing.

## How it works

```mermaid
flowchart LR
    U[User] --> API[FastAPI]
    API --> ROUTER[Task router and capability gate]
    ROUTER -->|Focused lookup| RAG[RAG: BM25 and dense-lite]
    ROUTER -->|Multi-hop or exhaustive task| RLM[RLM engine]
    RLM --> SBX[Sandboxed Python runtime]
    SBX -->|File mailbox| HANDLE[CorpusHandle]
    HANDLE --> STORE[(Versioned document store)]
    RAG --> STORE
    RLM --> MODEL[OpenAI-compatible model gateway]
    RAG --> MODEL
    RLM --> EVIDENCE[Evidence verifier and coverage ledger]
    EVIDENCE --> RESULT[Answer, evidence, coverage, and cost]
```

The router keeps ordinary lookups on the lower-latency RAG path. RLM and hybrid
routes require the configured model to pass a capability gate; otherwise, the
request falls back to RAG with an explanation. The coverage ledger describes the
scope examined by a run—it does not certify documents outside that scope.

## Why combine RAG and RLM?

Many knowledge-work questions are not simple lookups. Questions such as “Which
contracts are missing this clause?” or “How many incidents occurred for each
service?” require examining and comparing a collection of records. A conventional
RAG pipeline retrieves a ranked top-*k* set of passages. That is efficient for
finding a fact, but the retrieved sample does not prove that every relevant record
was found. Missing a passage can make an aggregate incomplete or make an “all clear”
answer incorrect.

RLM adds a controlled, programmatic way to inspect document structure, read selected
spans, and aggregate results across a scope. In this project, the execution is
budgeted and sandboxed, while a coverage ledger records which documents were
examined and evidence validation checks claims against cited text. This makes RLM
useful for tasks where completeness within a defined scope matters—not a universal
replacement for retrieval.

The hybrid design uses each approach where it fits:

1. **RAG handles focused lookups** with a fast ranked search.
2. **Hybrid retrieval narrows multi-document work** to a candidate set before deeper
   analysis.
3. **RLM handles aggregation and exhaustive review** when the task requires broader
   coverage and the model has passed the capability gate.

This routing aims to avoid paying the latency and model-call cost of RLM for every
question, while avoiding unsupported completeness claims from top-*k* retrieval.
Coverage only applies to the scope actually examined; for candidate-based hybrid
work, the quality of candidate selection still matters. See the
[benchmark report](docs/08-benchmark-report.md) and
[executive brief](docs/02-executive-brief.md) for the study results and caveats.

## Quick start

### Requirements

- Python 3.11 or newer
- pip

The default mock backend runs without an API key.

### Install and run the demo

```bash
python -m pip install -r requirements.txt
python -m pip install -e . --no-deps
python -m atlas.cli demo
```

The demo seeds the sample corpus, runs the capability gate and demo tasks, and
generates reports:

- `data/demo_report.html` — browsable summary
- `data/demo_report.md` — Markdown summary
- `data/demo_results.json` — run outputs, evidence, coverage, and costs
- `study/results/study.md` — study summary
- `data/ground_truth.json` — generated evaluation truth

To start the API and web UI after the demo:

```bash
python -m uvicorn atlas.api.app:app --host 127.0.0.1 --port 8080
```

Open <http://127.0.0.1:8080>. Select a demo pack, choose **Estimate**, then **Run**.

On Linux and macOS, the Makefile provides `make demo`, `make api`, `make test`,
`make study`, and `make verify`. On Windows, run the Python commands directly;
`make` may not be installed in your shell.

## Configure a real model

Atlas-RLM supports OpenAI chat-completions-compatible endpoints, including compatible
local servers and gateways. Set the backend and model configuration before running
the gate:

```bash
export ATLAS_MODEL_BACKEND=openai
export ATLAS_OPENAI_BASE_URL=http://127.0.0.1:8000/v1
export ATLAS_OPENAI_API_KEY=your-api-key
export ATLAS_ROOT_MODEL=your-strong-model
export ATLAS_SUB_MODEL=your-efficient-model

python -m atlas.cli seed --reset
python -m atlas.cli gate
python -m atlas.cli ask "Compare indemnification caps across all contracts." --user auditor
```

In PowerShell, set the same variables with `$env:NAME = "value"` before running the
Python commands. Replace the sample endpoint and model identifiers with values for
your provider. Treat API keys as secrets; do not commit them.

The capability gate is required before RLM mode is enabled. A missing or failed gate
causes the router to use RAG instead.

## API

Start the service as described above, then use the HTTP API:

```bash
curl -s http://127.0.0.1:8080/health

curl -s -X POST http://127.0.0.1:8080/api/estimate \
  -H 'content-type: application/json' \
  -d '{"question":"Count all errors by service"}'

curl -s -X POST http://127.0.0.1:8080/api/jobs \
  -H 'content-type: application/json' \
  -d '{"question":"List all contracts missing a termination clause","user":"auditor","kind":"contract_review","force_route":"rlm"}'

curl -s http://127.0.0.1:8080/api/jobs/<job_id>
curl -N http://127.0.0.1:8080/api/jobs/<job_id>/events
curl -s http://127.0.0.1:8080/api/runs
curl -s http://127.0.0.1:8080/api/runs/<run_a>/diff/<run_b>
curl -s "http://127.0.0.1:8080/api/audit?limit=20"
curl -s http://127.0.0.1:8080/metrics
```

The development authentication path uses the `X-User` header (default user:
`auditor`). OIDC is not implemented; production authentication must not rely on the
development header.

## Evaluation snapshot

The included study uses a generated corpus of 206 unique documents and a deterministic
scripted policy. These figures are harness measurements, not comparisons of real
language models:

| Evaluation | RAG | RLM |
|---|---:|---:|
| Missing-clause evidence recall at `k=10` | 33.3% | 100% in the tested scope |
| All relevant documents found at `k=10` | 0% | 100% coverage in the tested scope |
| Error events visible for counting at `k=10` | 55.8% | 100% exact aggregation |
| Lookup top-1 accuracy | 100% | 100% |
| Lookup latency in the local harness | 378 ms | 446 ms |
| 100-document exhaustive review latency | — | approximately 4.5 s |

These are small, synthetic, single-machine results; the mock backend has no model
cost. The RAG lookup latency is retrieval time, while RLM latency includes its
workflow, so treat the numbers as illustrative rather than a production performance
comparison. See the [benchmark report](docs/08-benchmark-report.md) for methods,
confidence intervals, and limitations.

## Security and deployment caveats

- The local subprocess sandbox is **not** an isolation boundary. Do not use it for
  untrusted workloads.
- The Docker sandbox applies restrictions, but it does not protect against kernel
  vulnerabilities. For hostile multi-tenant code, use a stronger runtime such as
  gVisor, Kata Containers, or Firecracker.
- OIDC/JWT validation and tenant isolation are not implemented. Do not expose the
  demo authentication model or run multiple tenants against a shared database.
- The Compose setup is a single-host demo. It uses a restricted Docker socket proxy,
  but is not a production control plane.
- SQLite, in-process jobs, the dense-lite retriever, and the scripted offline policy
  are demonstration components. Review the [security notes](docs/04-security.md)
  and [known limitations](docs/07-limitations.md) before deployment.

### Docker Compose demo

The Compose sandbox path is intended for Linux/macOS or Windows through WSL2. It
requires an absolute host path to the data directory because the Docker daemon
resolves sandbox bind mounts:

```bash
export ATLAS_HOST_DATA_DIR="$(pwd)/data"
export ATLAS_UID="$(id -u)"
export ATLAS_GID="$(id -g)"
mkdir -p "$ATLAS_HOST_DATA_DIR"
docker info
docker compose config --quiet
docker compose up --build
```

Open <http://127.0.0.1:8080>. On Windows, run this Compose workflow in WSL2. The
native local Python quick start is separate and uses the development subprocess
backend.

The Helm chart is a manifest skeleton, not a ready-to-run sandbox deployment. A
Kubernetes deployment needs a supported sandbox runtime and production-grade
authentication, storage, and job processing. See the [scaling guide](docs/06-scaling.md).

## Development and verification

Run the test suite and the built-in verification checks:

```bash
python -m pytest -q
python -m atlas.cli verify
```

Useful commands:

```bash
python -m atlas.cli seed --reset
python -m atlas.cli gate
python -m atlas.cli study --seeds 3
python -m atlas.cli bench
python -m atlas.cli serve --port 8080
```

`atlas.cli verify` exercises authorization, sandbox limits, budget handling, routing,
the capability gate, evidence/coverage, and audit behavior.

## Repository guide

| Path | Contents |
|---|---|
| `atlas/api/` | FastAPI application, jobs, server-sent events, and static UI |
| `atlas/corpus/` | Document storage, parsing, retrieval, access handle, and connectors |
| `atlas/evidence/` | Claim verification and coverage ledger |
| `atlas/governance/` | PII redaction |
| `atlas/llm/` | OpenAI-compatible client and mock backend |
| `atlas/rag/` | RAG pipeline |
| `atlas/rlm/` | RLM engine, budgets, cache, prompts, and answer protocol |
| `atlas/router/` | Classification, capability gate, and routing |
| `atlas/sandbox/` | Sandbox policies, runners, and backends |
| `docs/` | Research, architecture, security, operations, scaling, and evaluation |
| `eval/` | Generated evaluation corpus and benchmark probes |
| `study/` | Reproducible multi-seed study |
| `tests/` | Unit and integration tests |
| `deploy/` | Sandbox image and Helm chart skeleton |

Additional reading:

- [Research summary](docs/01-research.md)
- [Executive brief](docs/02-executive-brief.md)
- [Architecture](docs/03-architecture.md)
- [Security](docs/04-security.md)
- [Operations runbook](docs/05-runbook.md)
- [Scaling](docs/06-scaling.md)
- [Limitations](docs/07-limitations.md)
- [Benchmark report](docs/08-benchmark-report.md)

## License

Licensed under the [Apache License 2.0](LICENSE).
