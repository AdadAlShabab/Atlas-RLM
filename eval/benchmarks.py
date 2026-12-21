"""Public-style long-context probes (S-NIAH and OOLONG-like), small scale.

These are NOT official benchmark scores. They use a synthetic haystack and a
deterministic retrieval/scan scaffold, not a language model reader. They show
whether the needed evidence is even available to each architecture.
"""
from __future__ import annotations

import math
import random
import re
from collections import Counter
from pathlib import Path
from typing import Any

from atlas.util import write_json

WORDS = ("supply vendor policy control audit clause revenue segment incident service "
         "customer contract schedule notice liability indemnity record review").split()


def _sentence(rng: random.Random) -> str:
    return " ".join(rng.choice(WORDS) for _ in range(rng.randint(8, 18))) + "."


def make_sniah(length_chars: int, seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    target = f"MAGIC-{seed}-{length_chars}"
    parts: list[str] = []
    chars = 0
    while chars < length_chars:
        s = _sentence(rng)
        parts.append(s)
        chars += len(s) + 1
    insert_at = rng.randrange(len(parts) // 4, max(len(parts) // 4 + 1, 3 * len(parts) // 4))
    parts.insert(insert_at, f"The magic access code is {target}.")
    text = " ".join(parts)
    return {"text": text, "question": "What is the magic access code?",
            "answer": target, "tokens": len(text) // 4}


def make_oolong(n_records: int, seed: int) -> dict[str, Any]:
    rng = random.Random(seed)
    labels = ["red", "blue", "green", "amber"]
    lines = []
    counts = Counter()
    for i in range(n_records):
        label = rng.choice(labels)
        counts[label] += 1
        lines.append(f"record {i:06d} user u{i % 97:02d} region r{i % 5} label {label}")
    text = "\n".join(lines)
    return {"text": text, "question": "How many records have label blue?",
            "answer": counts["blue"], "counts": dict(counts), "tokens": len(text) // 4}


def _chunks(text: str, size: int = 2000) -> list[str]:
    return [text[i:i + size] for i in range(0, len(text), size)]


def _bm25_topk(text: str, query: str, k: int = 4) -> list[str]:
    chunks = _chunks(text)
    q = re.findall(r"[a-zA-Z0-9_-]+", query.lower())
    df = Counter()
    tfs = []
    for ch in chunks:
        toks = re.findall(r"[a-zA-Z0-9_-]+", ch.lower())
        tf = Counter(toks)
        tfs.append(tf)
        df.update(set(tf))
    n = len(chunks)
    scores = []
    for tf in tfs:
        score = 0.0
        for t in q:
            if t in tf:
                idf = math.log(1 + (n - df[t] + 0.5) / (df[t] + 0.5))
                score += idf * tf[t] / (tf[t] + 1.5)
        scores.append(score)
    order = sorted(range(n), key=lambda i: scores[i], reverse=True)[:k]
    return [chunks[i] for i in order]


def probe_sniah(lengths: list[int], seeds: list[int]) -> list[dict[str, Any]]:
    rows = []
    for chars in lengths:
        hits = exact = 0
        for seed in seeds:
            case = make_sniah(chars, seed)
            ctx = "\n".join(_bm25_topk(case["text"], case["question"], k=4))
            hits += 1 if case["answer"] in ctx else 0
            exact += 1 if case["answer"] in case["text"] else 0
        rows.append({"chars": chars, "tokens_approx": chars // 4,
                     "rag_top4_contains_answer": round(hits / len(seeds), 4),
                     "exhaustive_scan_contains_answer": round(exact / len(seeds), 4)})
    return rows


def probe_oolong(record_counts: list[int], seeds: list[int]) -> list[dict[str, Any]]:
    rows = []
    for n in record_counts:
        visible_ratio = []
        exact = 0
        for seed in seeds:
            case = make_oolong(n, seed)
            ctx = "\n".join(_bm25_topk(case["text"], case["question"], k=8))
            visible = len([1 for line in ctx.splitlines() if line.endswith("label blue")])
            visible_ratio.append(min(1.0, visible / case["answer"]) if case["answer"] else 0.0)
            scan = len(re.findall(r"label blue$", case["text"], re.M))
            exact += 1 if scan == case["answer"] else 0
        rows.append({"records": n, "tokens_approx": n * 11,
                     "rag_top8_visible_blue_fraction": round(sum(visible_ratio) / len(visible_ratio), 4),
                     "exhaustive_count_exact_rate": round(exact / len(seeds), 4)})
    return rows


def run_probes(seeds: list[int] | None = None, write: bool = True) -> dict[str, Any]:
    seeds = seeds or [1, 2, 3]
    report = {
        "note": ("Synthetic S-NIAH/OOLONG-style probes. No LLM reader is used: this measures "
                 "whether the evidence is present for RAG vs an exhaustive scan. It is not an "
                 "official benchmark score and does not reproduce the paper's tables."),
        "sniah": probe_sniah([32_000, 128_000, 512_000], seeds),
        "oolong": probe_oolong([1_000, 4_000, 16_000], seeds),
        "seeds": seeds,
    }
    if write:
        out = Path("eval/results")
        out.mkdir(parents=True, exist_ok=True)
        write_json(out / "probes.json", report)
    return report
