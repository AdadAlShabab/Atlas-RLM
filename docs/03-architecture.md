# Architecture

## System view

```mermaid
flowchart LR
  U[User / SSO] --> API[FastAPI API + jobs]
  API --> R[Task router + capability gate]
  R -->|lookup| RAG[RAG: BM25 + dense-lite + rerank]
  R -->|multi-hop / exhaustive| HYB[Scope selection]
  HYB --> RLM[RLM engine]
  RAG --> STORE[(Document store<br/>versions, ACL, chunks)]
  RLM --> SBX[Sandbox<br/>no network, read-only root]
  SBX <-->|file mailbox RPC| H[CorpusHandle<br/>entitlement check at call time]
  H --> STORE
  RLM --> GW[Model gateway<br/>OpenAI-compatible / vLLM]
  RAG --> GW
  RLM --> LEDGER[Coverage ledger + verifier]
  RLM --> OBS[OTel / JSONL trajectory]
  API --> AUDIT[(Immutable audit log)]
  R --> AUDIT
  LEDGER --> OUT[Answer + evidence + coverage + cost]
  RAG --> OUT
```

## Trust boundaries

```mermaid
flowchart TB
  subgraph B1["Boundary 1: user to platform"]
    USER[User] -->|OIDC token| API[API]
  end
  subgraph B2["Boundary 2: platform to model"]
    API --> GW[Model gateway]
  end
  subgraph B3["Boundary 3: platform to code execution"]
    RLM[RLM engine] -->|code only| SBX[Sandbox container]
    SBX -->|file mailbox, no network| HANDLE[CorpusHandle proxy]
  end
  subgraph B4["Boundary 4: corpus to storage"]
    HANDLE -->|SQL, parameterised| DB[(SQLite/Postgres)]
  end
  subgraph B5["Boundary 5: document to model context"]
    DB -->|untrusted text| GW
  end
```

Rules:
1. The sandbox never gets a database credential, an API key, or the whole corpus.
2. Every corpus call is checked against the **calling user’s** groups at call time.
3. Document text is always wrapped and labelled untrusted in model prompts.
4. The model gateway is the only network egress for model calls. The sandbox has no
   egress at all in the Docker backend.
5. Audit events are append-only at the application layer; production should ship
   them to an append-only sink (WORM bucket / SIEM).

## Components

| Component | File | Responsibility | Failure behaviour |
|---|---|---|---|
| Document store | `atlas/corpus/store.py` | versions, ACL, chunks, audit, gate results, jobs | SQLite in demo; Postgres adapter is the production path |
| Parser | `atlas/corpus/parse.py` | headings, tables, markers, offsets | keeps offsets; no silent re-chunking |
| CorpusHandle | `atlas/corpus/handle.py` | manifest, outline, read_slice, grep, stat, list | denies by default; audits every call |
| Retriever | `atlas/corpus/index.py` | BM25 + dense-lite + phrase/heading rerank | pre-filters ACL before scoring |
| Sandbox | `atlas/sandbox/*` | isolated Python REPL, policy check, limits | kills on timeout; returns error, never host execution |
| RLM engine | `atlas/rlm/engine.py` | loop, recursion, budgets, cache, persistence | partial result with explicit stop reason |
| Scripted policy | `atlas/rlm/scripted.py` | offline reference root | labelled mock; not a model |
| Answer protocol | `atlas/rlm/answer.py` | schema + claim validation | drops invalid claims, marks partial |
| Verifier | `atlas/evidence/verifier.py` | claim → cited span check | lexical default; optional LLM judge |
| Coverage ledger | `atlas/evidence/ledger.py` | examined vs manifest | lists every missing document |
| Router | `atlas/router/*` | classify, gate, estimate, route | falls back to RAG with a reason |
| Service | `atlas/service.py` | orchestration, escalation, fallback, consensus | never hides a fallback label |
| Jobs/API | `atlas/api/*` | async jobs, SSE, UI, diff | cancellation at next budget check |
| Observability | `atlas/observability/tracing.py` | JSONL spans; optional OTLP | local viewer works offline |

## Request lifecycle

1. Authenticate (or use the demo header). Resolve groups.
2. Classify the question; check the capability gate for RLM/hybrid.
3. Return a pre-flight estimate. Expensive runs require approval.
4. For RLM: create a run id, a coverage ledger, and a CorpusHandle bound to the user.
5. Start an ephemeral sandbox. Send code one cell at a time.
6. Sandbox calls the corpus through a file mailbox. The host authorises each call,
   records the span, and enforces budgets.
7. The root sets a structured `answer` dict. The host validates content and claims.
8. The verifier checks each claim against its cited span. The ledger reconciles the
   examined set with the manifest.
9. Persist the run, trajectory, evidence, coverage, and cost report. Emit an audit
   event. Return a partial result if any budget stopped the run.

## Why a file mailbox instead of a socket

- It works with `--network none` and with no open port.
- It works on Windows, Linux, and inside Docker without host networking.
- It makes the sandbox-to-corpus protocol explicit and auditable.
- It is slower than a socket; for the demo corpus that is acceptable. At 10M+
  documents, use a scoped socket/RPC with mTLS and per-run tokens, and keep the same
  authorisation checks.

## Scale design

- **Scope first.** For corpora that do not fit in one sandbox, use metadata filters,
  BM25/dense candidates, folder/entity scoping, and time windows before RLM.
- **Report candidate recall.** The coverage ledger only certifies the scope it is
  given. The hybrid response includes candidate count and the harness measures
  candidate recall against seeded truth.
- **Shard by document.** The engine reads slices, so a document larger than the
  sandbox memory is still addressable by offset. The 20k-char slice cap is a policy,
  not a storage limit.
- **Cache by content hash.** Sub-call results are keyed by model + prompt + context,
  so unchanged document versions reuse results.
- **Checkpoint.** Runs persist a trajectory and can be replayed; a production
  checkpoint store should persist REPL state and the ledger after each step.

## Honest limits

- SQLite and the in-process job executor are demo infrastructure. Postgres + Redis
  or Temporal is the production path; the interfaces are intentionally small.
- The Docker backend isolates network and filesystem; it does not protect against
  kernel exploits. Use gVisor, Kata, or Firecracker for hostile multi-tenant code.
- The scripted policy is not an LLM. Real model behaviour, including prompt
  injection compliance, must be measured with the configured model.
