# Scaling roadmap

## Current demo envelope

- 206 document rows, ~315k characters (~80k tokens), SQLite, in-process jobs.
- One sandbox per run, started on demand.
- No distributed queue, no sharding, no multi-region.
- `make demo` and the study run on one machine in a few minutes.

## Target: 1M–10M+ documents

### Storage and indexing

1. Move documents, versions, chunks, audit, and jobs to Postgres.
2. Use pgvector or Qdrant for dense vectors; keep BM25 in Postgres (`tsvector`) or
   OpenSearch. Pre-filter ACL in the same query.
3. Partition by tenant and source. Keep a manifest table per scope with content
   hashes so the coverage ledger can be reconciled without scanning documents.
4. Store parsed structure (sections, tables, clause markers, page/offset maps) as
   JSONB, not as flattened text.

### Scope selection

The sandbox must never receive 10M documents. The production flow is:

1. Metadata filter (tenant, source, date, jurisdiction, document type).
2. Candidate generation (BM25 + dense + entity/folder links), k = 50–500.
3. Optional cheap classifier/reranker to pick a scope of 10–100 documents.
4. RLM over that scope, with the coverage ledger limited to the scope.
5. Report candidate recall and the scope definition in the answer. If the task
   needs global completeness, say that the scope was narrowed and why.

### Execution

- Replace the in-process job executor with Redis + RQ/Celery or Temporal.
- Keep workers stateless; store run state and checkpoints in Postgres/S3.
- Warm pool of sandbox containers per node; pre-pull images; use a sandbox
  autoscaler (KEDA on queue depth).
- Use gVisor, Kata, or Firecracker for multi-tenant hostile code. Docker alone is
  not a hard multi-tenant boundary.
- Stream events to a durable log (Kafka/Redis Streams) for replay and audit.

### Model gateway

- Route by residency and model capability. Keep the gate results in Postgres.
- Cache sub-calls by (model, prompt hash, document version hash).
- Enforce per-tenant token and dollar budgets at the gateway, not only in the app.
- Track p95/p99 cost per task class; cap the tail with a hard per-run ceiling.

### Multi-region

- Keep document text in the region of residency. Route the model call to an
  approved in-region endpoint. Do not replicate raw text across regions for
  convenience.
- Run control plane (routing, gate, budgets) region-local; aggregate only
  non-sensitive metrics centrally.
- Audit logs ship to a regional immutable store, then a central SIEM with redaction.

## Capacity sketch (measure, do not trust)

For a 1M-document corpus with 8k-char documents:
- Parsing: parallel workers; budget hours, not minutes.
- Embedding: depends on model and hardware; batch and cache.
- RLM run over 50 candidates: 50–300 model calls, 1–5 minutes, dollars not cents.
- Lookup RAG: one embedding + one generation, sub-second to a few seconds.

The break-even between hybrid RAG and RLM is corpus- and task-dependent. Measure it
with the harness on your documents before committing to a budget.

## Kubernetes notes

- API Deployment + HPA on CPU/queue depth.
- Worker Deployment with a sandbox runtime class (`runsc` or Kata).
- Postgres (managed or operator), object storage, vector store.
- NetworkPolicy: workers may reach the model gateway and DB only; sandbox pods have
  no egress.
- PodSecurity restricted; read-only root; seccomp RuntimeDefault; no host mounts.
- The provided Helm chart is a starting point, not a hardened production deployment.

## Million-document completeness

Completeness at 10M documents is a distributed-systems problem:
- The manifest must be complete and versioned.
- The ledger must record which shards were examined, not just which documents.
- The run must be resumable; a lost worker must not silently shrink coverage.
- The answer must say “scope = X of Y documents” and include the scope definition.
- Global completeness can only be claimed if every shard was processed and the
  manifest reconciles. Anything else is a partial result.
