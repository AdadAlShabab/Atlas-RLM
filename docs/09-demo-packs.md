# Demo packs

All packs run on the seeded corpus (`python -m atlas.cli demo`). Each has a query,
scope, seeded ground truth, and an expected output. The UI loads them from the
“Demo pack” selector. Raw truth: `data/ground_truth.json`.

## D1 — Contract portfolio review

- Data: 100 active vendor contracts, 10 superseded versions, 11 amendments.
- Query: compare indemnification and termination terms; list median cap, outlier
  caps, contracts missing an indemnity cap, contracts missing a termination clause.
- Seeded: median 12×; 38 outliers; 4 missing termination; 2 missing indemnity;
  11 amended (last clause wins).
- Expected: exact sets, one claim per clause with document id, version, offsets.
- Actual: complete, 100/100 documents, 194/194 claims supported, ~4.4 s.
- Why RAG fails: missing-clause documents are not query-similar. Top-10 saw 33% of
  them; no completeness certificate.

## D2 — Regulatory compliance gap analysis

- Data: 24 policies across DE, US, SG, UK; controls AC-1..AC-12.
- Query: map every policy to the framework; list controls no policy covers.
- Seeded: AC-12 is never documented; each jurisdiction is missing AC-12.
- Expected: missing = [AC-12], with evidence for every covered control.
- Actual: complete, 24/24 documents, 11/11 claims supported.
- Why RAG fails: a top-k sample cannot prove absence. It can only show what it saw.

## D3 — Audit/log sweep

- Data: 36 log documents for services alpha/beta/gamma, Jan–Apr 2025.
- Query: count every error, group by service, report the monthly trend.
- Seeded: 150 errors total: alpha 68 (5,12,20,31 by month), beta 40
  (10,9,11,10), gamma 42 (3,4,30,5).
- Expected: exact counts and the gamma spike in March.
- Actual: exact, 36/36 documents, 3/3 claims.
- Why RAG fails: top-10 exposed 56% of records; a model cannot count what it cannot
  see.

## D4 — Codebase-wide deprecated API scan

- Data: 36 code documents across billing, web, data, auth.
- Query: find all deprecated API usage; count by API and repository.
- Seeded: md5_hash 42, execute_query 29, requests.get 25, old_auth 25 (seed 7).
- Expected: exact counts by API and repo, with cited markers.
- Actual: exact, 36/36 documents, 80/80 claims.
- Why RAG fails: a repo-wide scan needs every file, not the nearest chunks.

## D5 — Lookup (RAG wins)

- Query: “What termination notice does CON-0042 require?” (the sampled doc varies
  by seed).
- Expected: the seeded day count.
- Actual: RAG top-1 100%, RLM also correct. Route auto → RAG.

## D6 — Aggregation (RLM wins)

- Query: count error events for service alpha.
- Expected: seeded count.
- Actual: RLM exact; RAG context exposed ~56%.

## D7 — Version/amendment (handle wins)

- Query: effective indemnity cap for an amended contract.
- Expected: the amendment value, not the base value.
- Actual: RLM 100%; RAG top-5 contained 60% superseded passages on average.

## Running a pack

```bash
python -m atlas.cli seed --reset
python -m atlas.cli gate
python -m atlas.cli ask "List every contract missing a termination clause." --user auditor
```

Or open the UI, select the pack, press Estimate, then Run. The result shows the
answer, evidence table, coverage ledger, cost, and trajectory.
