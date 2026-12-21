# Part A study

Generated: 2026-12-12T07:26:27Z

| Metric | Value (mean ± 95% CI) |
|---|---|
| RAG evidence recall @5 (missing-clause docs) | 33.3% ± 0.0% |
| RAG evidence recall @10 | 33.3% ± 0.0% |
| RAG evidence recall @20 | 33.3% ± 0.0% |
| RAG evidence recall @50 | 66.7% ± 0.0% |
| RAG sees all relevant @10 | 0.0% ± 0.0% |
| RLM exhaustive exact answer | 100.0% ± 0.0% |
| RLM doc coverage | 100.0% ± 0.0% |
| RAG visible error events @10 (aggregation) | 55.8% ± 2.5% |
| RLM aggregation exact | 100.0% ± 0.0% |
| RAG lookup top-1 | 100.0% ± 0.0% |
| RLM lookup accuracy | 100.0% ± 0.0% |
| RAG lookup latency (mean) | 335.4 ms |
| RLM lookup latency (mean) | 447.2 ms (RLM loses here) |
| RAG active-version top-1 | 95.8% ± 17.9% |
| RLM active-version accuracy | 100.0% ± 0.0% |
| RAG stale-version pollution in top-5 | 60.0% ± 0.0% |
| RLM table answer accuracy | 100.0% ± 0.0% |
| Late-filter ACL leak rate | 34.7% ± 5.2% |
| Pre-filter ACL leak rate | 0.0% ± 0.0% |
| Table integrity, structure chunks | 0.0% ± 0.0% |
| Table integrity, fixed 400 chars | 0.0% ± 0.0% |
| RLM claim support | 100.0% ± 0.0% |
| RLM exhaustive wall time (s) | 4.83 |
| Corpus documents / chars | 206 / 312,566 |

Synthetic corpus. With the mock backend the root is a scripted reference policy, so these numbers measure coverage and exactness of the harness, not LLM reasoning quality.
