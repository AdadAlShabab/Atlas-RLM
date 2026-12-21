# Executive brief — RAG, RLM, and what to deploy

## The short version

RAG is not outdated. It is the cheapest, fastest, most predictable way to answer a
question whose answer lives in one or two places. It is structurally weak when the
task needs **all** the documents, a count across them, a comparison of many items,
or a guarantee that nothing was missed. Adding more top-k does not create a
completeness guarantee; it adds cost and noise.

Recursive Language Models (RLMs) let a model write code over the corpus, inspect
structure, and call cheaper sub-models on small pieces. That gives a real path to
exhaustive review and exact aggregation. It also adds cost, latency, variance and a
new attack surface: generated code, long loops, and documents that contain
instructions.

The defensible enterprise design is a **router plus a hybrid**: RAG for lookups,
retrieval to narrow the scope, then RLM over the candidate set when the task needs
completeness. Gate RLM mode per model. Show the cost first. Record what was
examined and what was skipped.

## What the evidence supports

- The RLM paper reports large gains on long-context aggregation and pairwise tasks
  (arXiv:2512.24601v3, GPT-5: BrowseComp-Plus 91.3 vs 51.0 for CodeAct+BM25;
  OOLONG-Pairs 58.0 vs 24.7). These are reported, not reproduced here at full scale.
- An independent reproduction found depth 2 can **reduce** accuracy and inflate
  latency from seconds to minutes (arXiv:2603.02615). Default depth must be 1, and
  tuned per model.
- Enterprise RAG failure literature documents retrieval, chunking, consolidation
  and evaluation failures (Barnett et al. 2024; Leung et al. EACL 2026; Garani,
  TrustNLP 2026). It does not support a precise “70–80% of projects fail” number;
  that is a vendor claim and is labelled unverified here.

## The decision rule

```mermaid
flowchart TD
  Q[User question] --> C{Classify}
  C -->|O(1) lookup, one fact| R[RAG top-k]
  C -->|multi-hop O(k), 2-10 docs| H[Hybrid: retrieve candidates, RLM over them]
  C -->|aggregation O(n) or audit| G{Capability gate passed?}
  C -->|pairwise O(n^2)| H2[Hybrid + pairwise RLM, strict budget]
  G -->|yes| L[RLM over full entitled scope]
  G -->|no| R2[RAG + explicit "not complete" label]
  R -->|low confidence or contradiction| E{Pre-flight estimate approved?}
  E -->|yes| L
  E -->|no| R3[Return RAG answer with warning]
  L --> B{Budget hit?}
  B -->|yes| P[Partial result + coverage ledger]
  B -->|no| A[Answer + evidence + coverage + cost]
  H --> A
  H2 --> A
  R --> A
  R2 --> A
```

## Task classes

| Class | Example | Default | Why | Typical cost | Completeness |
|---|---|---|---|---|---|
| O(1) lookup | “What notice does CON-0042 require?” | RAG | one passage, sub-second, cheap | lowest | not needed |
| O(k) multi-hop | “Which policy covers AC-7 and which amendment changes it?” | Hybrid | retrieval narrows, RLM joins evidence | medium | candidate-scoped |
| O(n) aggregation | “Count all P1 incidents by service” | RLM | must see every record; code counts exactly | higher | certified by ledger |
| O(n) audit | “List every contract missing a clause” | RLM | absence requires checking every document | higher | certified by ledger |
| O(n²) pairwise | “Compare every contract with every other” | Hybrid + RLM | needs candidate pruning and a hard budget | highest | scoped |

Rules of thumb, to be measured on your corpus, not assumed:
- If the answer fits in one retrieved passage, RAG wins on cost and latency.
- If a wrong answer due to a missing document is unacceptable, use RLM or state
  plainly that the RAG answer is not complete.
- If the corpus is too large for one sandbox, select scope first (metadata, BM25,
  dense, folder/entity), then run RLM over the scope and report candidate recall.

## What this repo demonstrates

On a seeded corpus of 206 documents, with the offline reference policy:
- RAG evidence recall for missing-clause documents stayed at 33% at k=5/10/20 and
  reached 67% at k=50; it never saw all relevant documents, so it cannot certify
  completeness. RLM answered the exhaustive task exactly with 100% document coverage
  and 194 supported claims in about 4–7 seconds.
- RAG’s top-10 context exposed 57% of error events for a counting task; RLM counted
  exactly (150/150).
- RAG’s top-5 context contained 60% superseded passages when old versions were
  indexed, even when the top hit was active. A model can pick the wrong clause from
  that context; the version-aware handle read only active versions.
- A late-filtering design exposed 35% of retrieved passages to a user without
  entitlement; pre-filtering exposed 0%.
- Lookup was the opposite: RAG top-1 was 100%, and it is far cheaper. This is why
  lookups still route to RAG.
- These are harness measurements with a scripted policy. They are not a claim about
  GPT-5, Claude, or Qwen quality. Re-run with a real backend and the gate before
  quoting them internally.

## What not to claim

- Do not say “RAG is dead”. The data does not support it.
- Do not say “RLM is always better”. Depth and model dependence are real.
- Do not promise completeness from a top-k pipeline.
- Do not quote a vendor failure rate without the named study and method.
- Do not enable RLM mode for a model that has not passed the calibration gate.
