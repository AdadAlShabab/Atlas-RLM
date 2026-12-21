"""Seeded synthetic enterprise corpus with exact ground truth.

All numbers are generated, not sampled from a vendor report. The generator is
deterministic for a given seed, so a failure can be replayed exactly.
"""
from __future__ import annotations

import random
from dataclasses import dataclass, field
from typing import Any

JURISDICTIONS = ["DE", "US", "SG", "UK"]
BASE_CAPS = [2, 4, 6, 8, 12, 12, 12, 12, 18, 24]
TERM_DAYS = [30, 60, 90]
CONTROLS = [f"AC-{i}" for i in range(1, 13)]
SERVICES = ["alpha", "beta", "gamma"]
MONTHS = ["2025-01", "2025-02", "2025-03", "2025-04"]
APIS = ["execute_query", "old_auth", "md5_hash", "requests.get"]
REPOS = ["billing", "web", "data", "auth"]


@dataclass
class GenDoc:
    doc_id: str
    version: str
    title: str
    source: str
    path: str
    acl: list[str]
    text: str
    effective_date: str
    status: str = "active"
    superseded_by: str | None = None
    meta: dict[str, Any] = field(default_factory=dict)


@dataclass
class CorpusBundle:
    docs: list[GenDoc]
    truth: dict[str, Any]


def _filler(rng: random.Random, topic: str, n: int = 3) -> str:
    clauses = [
        f"The parties agree that {topic} is performed in accordance with the applicable schedule.",
        "Each party will keep the other informed of any material change that affects this section.",
        "Terms in this section are subject to the definitions in Section 1 and any later amendment.",
        "The obligations survive termination for the period required by applicable law.",
        "Records related to this section are retained for seven years unless a longer period applies.",
    ]
    return " ".join(rng.sample(clauses, k=min(n, len(clauses))))


def contract_doc(rng: random.Random, idx: int, acl: list[str]) -> tuple[GenDoc, dict[str, Any]]:
    doc_id = f"CON-{idx:04d}"
    jurisdiction = rng.choice(JURISDICTIONS)
    cap = rng.choice(BASE_CAPS)
    base_cap = cap
    liab = rng.choice([2, 3, 6, 12])
    days = rng.choice(TERM_DAYS)
    missing_term = idx % 23 == 0
    missing_indemnity = idx % 37 == 0
    amended = idx % 9 == 0
    amendment_cap = rng.choice([1, 2, 2, 4])
    effective = f"2025-{rng.randint(1, 6):02d}-{rng.randint(1, 28):02d}"
    version = "2" if idx <= 10 else "1"
    status = "active"
    lines = [
        f"# Vendor Services Agreement {doc_id}",
        f"DOC-ID: {doc_id}", f"VERSION: {version}", f"EFFECTIVE: {effective}",
        f"ACL: {','.join(acl)}", "SOURCE: contracts", f"JURISDICTION: {jurisdiction}",
        f"STATUS: {status}", "",
        "## 1. Parties and Scope",
        f"This Vendor Services Agreement is made between Northwind Group and Vendor {idx:03d}. "
        f"The vendor supplies hosted software and support services in {jurisdiction}. "
        + _filler(rng, "the services", 3), "",
        "## 2. Fees and Payment",
        f"Customer pays an annual fee of USD {rng.randint(80, 900) * 1000:,}. Invoices are due in 30 days. "
        + _filler(rng, "payment", 2), "",
        "## 3. Confidentiality",
        "Each party protects confidential information with reasonable care. "
        + _filler(rng, "confidentiality", 2), "",
        "## 4. Indemnification",
    ]
    if not missing_indemnity:
        lines.append("Vendor shall indemnify Customer against third-party claims arising from the services. "
                     f"The aggregate indemnification cap is {cap}x the annual fees paid. "
                     f"[CLAUSE:INDEMNITY_CAP={cap}x]")
    else:
        lines.append("The parties have not agreed an indemnification cap in this version. "
                     "Indemnification is subject to the general liability section.")
    lines += ["", "## 5. Limitation of Liability",
              f"Except for excluded claims, each party's aggregate liability is capped at {liab}x the fees paid. "
              f"[CLAUSE:LIABILITY_CAP={liab}x]", "",
              "## 6. Data Protection",
              "The vendor processes personal data only on documented instructions. "
              + _filler(rng, "data protection", 2), "",
              "## 7. Termination"]
    if missing_term:
        lines.append("Termination is governed by the master agreement. No notice period is recorded in this document.")
    else:
        lines.append(f"Either party may terminate for convenience with {days} days written notice. "
                     f"[CLAUSE:TERMINATION_DAYS={days}]")
    lines += ["", "## 8. Governing Law",
              f"This agreement is governed by the laws of {jurisdiction}. " + _filler(rng, "governing law", 2),
              "", "## 9. Amendment History"]
    if amended:
        lines += [f"Amendment A-2025-{idx:02d} is effective 2025-08-01 and is recorded in Section 10."]
        lines += ["", "## 10. Amendment A-2025-%02d" % idx,
                  "This amendment supersedes Section 4. Effective 2025-08-01, the aggregate "
                  f"indemnification cap is {amendment_cap}x the annual fees. "
                  f"[AMENDS:4] [CLAUSE:INDEMNITY_CAP={amendment_cap}x]"]
        cap = amendment_cap
    else:
        lines.append("No amendments have been executed.")
    text = "\n".join(lines) + "\n"
    doc = GenDoc(doc_id, version, f"Vendor Agreement {doc_id}", "contracts",
                 f"contracts/{doc_id}.md", acl, text, effective)
    truth = {"doc_id": doc_id, "cap": cap, "cap_num": cap, "liability": liab,
             "termination_days": None if missing_term else days,
             "missing_termination": missing_term, "missing_indemnity": missing_indemnity,
             "amended": amended, "jurisdiction": jurisdiction}

    if idx <= 10:
        old_lines = [ln for ln in lines if "AMENDS:4" not in ln]
        old_text = "\n".join(old_lines) + "\n"
        old_text = (old_text.replace(f"VERSION: {version}", "VERSION: 1")
                    .replace(f"EFFECTIVE: {effective}", "EFFECTIVE: 2024-01-01")
                    .replace(f"[CLAUSE:INDEMNITY_CAP={cap}x]",
                             f"[CLAUSE:INDEMNITY_CAP={base_cap}x]"))
        old = GenDoc(doc_id, "1", f"Vendor Agreement {doc_id}", "contracts",
                     f"contracts/{doc_id}.md", acl, old_text,
                     "2024-01-01", status="superseded", superseded_by=version,
                     meta={"note": "superseded version kept for audit"})
        return doc, {"active": truth, "superseded": old}
    return doc, {"active": truth}


def policy_doc(rng: random.Random, i: int, jurisdiction: str) -> tuple[GenDoc, dict[str, Any]]:
    doc_id = f"POL-{jurisdiction}-{i:02d}"
    # AC-12 is deliberately never documented, so the gap analysis has a seeded gap.
    covered = sorted(rng.sample(CONTROLS[:-1], k=rng.randint(5, 8)))
    lines = [
        f"# {jurisdiction} Information Security Policy {i:02d}",
        f"DOC-ID: {doc_id}", "VERSION: 1", f"EFFECTIVE: 2025-0{rng.randint(1,6)}-01",
        f"ACL: compliance,legal", "SOURCE: policies", f"JURISDICTION: {jurisdiction}",
        "STATUS: active", "", "## 1. Purpose",
        f"This policy sets the minimum controls for {jurisdiction}. " + _filler(rng, "the control baseline", 2),
        "", "## 2. Control Mapping"]
    for c in covered:
        lines.append(f"- Control {c} is implemented and reviewed annually. [CONTROL:{c}]")
    lines += ["", "## 3. Exceptions",
              "Any exception needs written approval from the risk committee and a review date.",
              "", "## 4. Review",
              "The control owner reviews this policy every twelve months. " + _filler(rng, "review", 2)]
    text = "\n".join(lines) + "\n"
    return GenDoc(doc_id, "1", f"{jurisdiction} Policy {i:02d}", "policies",
                  f"policies/{jurisdiction}/{doc_id}.md", ["compliance", "legal"], text,
                  "2025-01-01"), {"doc_id": doc_id, "jurisdiction": jurisdiction, "controls": covered}


def log_doc(rng: random.Random, service: str, month: str, count: int, i: int) -> tuple[GenDoc, dict[str, Any]]:
    doc_id = f"LOG-{service}-{month}-{i:02d}"
    lines = [f"# Incident log {service} {month}", f"DOC-ID: {doc_id}", "VERSION: 1",
             f"EFFECTIVE: {month}-01", "ACL: support,ops", "SOURCE: logs",
             f"STATUS: active", "", "## Events"]
    codes = ["DB_TIMEOUT", "AUTH_FAIL", "QUEUE_BACKLOG", "HTTP_500", "DISK_FULL"]
    for n in range(count):
        day = (n % 28) + 1
        code = rng.choice(codes)
        lines.append(f"{month}-{day:02d}T{n % 24:02d}:{n % 60:02d}:00Z ERROR [ERROR:{code}] "
                     f"service={service} host={service}-{n % 4} trace={rng.randrange(10**6):06d}")
    text = "\n".join(lines) + "\n"
    return GenDoc(doc_id, "1", f"{service} {month} log", "logs", f"logs/{service}/{doc_id}.md",
                  ["support", "ops"], text, f"{month}-01"), {"service": service, "month": month, "count": count}


def code_doc(rng: random.Random, repo: str, i: int) -> tuple[GenDoc, dict[str, Any]]:
    doc_id = f"CODE-{repo}-{i:02d}"
    uses = {api: rng.randint(0, 3) for api in rng.sample(APIS, k=rng.randint(1, 3))}
    lines = [f"# Legacy module {repo}/{i:02d}", f"DOC-ID: {doc_id}", "VERSION: 1",
             "EFFECTIVE: 2025-01-01", "ACL: engineering", "SOURCE: code",
             "STATUS: active", "", f"## File: {repo}/module_{i:02d}.py", "```python", "import legacy"]
    for api, n in uses.items():
        for k in range(n):
            lines.append(f"client.{api}(arg{k})  # [DEPRECATED:{api}]")
    lines += ["```", "", "## Notes", "This module has no owner and is scheduled for migration."]
    text = "\n".join(lines) + "\n"
    return GenDoc(doc_id, "1", f"{repo} module {i:02d}", "code", f"{repo}/module_{i:02d}.py",
                  ["engineering"], text, "2025-01-01"), {"repo": repo, "uses": uses}


def filing_doc(rng: random.Random, i: int) -> tuple[GenDoc, dict[str, Any]]:
    doc_id = f"FIL-2025-{i:02d}"
    rows = [(f"Segment {j}", rng.randint(100, 900), rng.randint(50, 300)) for j in range(1, 7)]
    total_rev = sum(r[1] for r in rows)
    lines = [f"# Annual Filing {doc_id}", f"DOC-ID: {doc_id}", "VERSION: 1",
             "EFFECTIVE: 2025-03-01", "ACL: finance,legal", "SOURCE: filings",
             "STATUS: active", "", "## 1. Segment Revenue",
             "| Segment | Revenue | Cost |", "|---|---:|---:|"]
    for name, rev, cost in rows:
        lines.append(f"| {name} | {rev} | {cost} |")
    lines += [f"| Total | {total_rev} | {sum(r[2] for r in rows)} |", "",
              "## 2. Footnotes",
              f"Revenue is reported in USD millions. Total includes intercompany eliminations of "
              f"{rng.randint(1, 20)} million. [CLAUSE:TOTAL_REVENUE={total_rev}]",
              "", "## 3. Management Commentary",
              "Segment results reflect the new reporting structure adopted this year. " + _filler(rng, "reporting", 2)]
    text = "\n".join(lines) + "\n"
    return GenDoc(doc_id, "1", f"Filing {doc_id}", "filings", f"filings/{doc_id}.md",
                  ["finance", "legal"], text, "2025-03-01"), {"doc_id": doc_id,
                                                                  "total_revenue": total_rev}


def generate(seed: int = 7, contracts: int = 100, policies: int = 24,
             logs: int = 40, code: int = 36, filings: int = 10) -> CorpusBundle:
    rng = random.Random(seed)
    docs: list[GenDoc] = []
    contract_truth: list[dict[str, Any]] = []
    superseded: list[GenDoc] = []
    for i in range(1, contracts + 1):
        acl = (["legal"] if (i % 13 == 0 or i % 41 == 0)
               else (["legal", "finance", "procurement"] if i % 3 else ["legal", "finance"]))
        doc, truth = contract_doc(rng, i, acl)
        docs.append(doc)
        contract_truth.append(truth["active"])
        if "superseded" in truth:
            superseded.append(truth["superseded"])
    docs.extend(superseded)

    policy_truth = []
    for i in range(1, policies + 1):
        jur = JURISDICTIONS[(i - 1) % len(JURISDICTIONS)]
        doc, t = policy_doc(rng, i, jur)
        docs.append(doc)
        policy_truth.append(t)

    log_truth = []
    counts_by_service_month = {s: {m: 0 for m in MONTHS} for s in SERVICES}
    seeded = {"alpha": [5, 12, 20, 31], "beta": [10, 9, 11, 10], "gamma": [3, 4, 30, 5]}
    per = max(1, logs // (len(SERVICES) * len(MONTHS)))
    n = 0
    for service in SERVICES:
        for mi, month in enumerate(MONTHS):
            total = seeded[service][mi]
            parts = max(1, min(per, total))
            base = total // parts
            rem = total - base * parts
            for p in range(parts):
                n += 1
                cnt = base + (1 if p < rem else 0)
                doc, t = log_doc(rng, service, month, cnt, n)
                docs.append(doc)
                log_truth.append(t)
                counts_by_service_month[service][month] += cnt

    code_truth = []
    for repo in REPOS:
        for i in range(1, code // len(REPOS) + 1):
            doc, t = code_doc(rng, repo, i)
            docs.append(doc)
            code_truth.append(t)

    filing_truth = []
    for i in range(1, filings + 1):
        doc, t = filing_doc(rng, i)
        docs.append(doc)
        filing_truth.append(t)

    active_contracts = [t for t in contract_truth]
    caps = sorted(t["cap_num"] for t in active_contracts)
    median = caps[len(caps) // 2]
    outliers = [t["doc_id"] for t in active_contracts
                if not t["missing_indemnity"]
                and (t["cap_num"] <= max(2, median / 3) or t["cap_num"] >= median * 2)]
    missing_term = [t["doc_id"] for t in active_contracts if t["missing_termination"]]
    missing_indem = [t["doc_id"] for t in active_contracts if t["missing_indemnity"]]
    amended = [t["doc_id"] for t in active_contracts if t["amended"]]

    missing_controls: dict[str, list[str]] = {}
    for jur in JURISDICTIONS:
        covered = set()
        for t in policy_truth:
            if t["jurisdiction"] == jur:
                covered.update(t["controls"])
        missing_controls[jur] = [c for c in CONTROLS if c not in covered]

    code_counts: dict[str, int] = {}
    code_by_repo: dict[str, dict[str, int]] = {}
    for t in code_truth:
        for api, n_uses in t["uses"].items():
            code_counts[api] = code_counts.get(api, 0) + n_uses
            code_by_repo.setdefault(t["repo"], {}).setdefault(api, 0)
            code_by_repo[t["repo"]][api] += n_uses

    log_counts = {s: sum(counts_by_service_month[s].values()) for s in SERVICES}
    total_logs = sum(log_counts.values())

    lookup_truth = next(t for t in active_contracts if t["termination_days"] is not None)
    superseded_ids = {d.doc_id for d in docs if d.status == "superseded"}
    version_truth = next((t for t in active_contracts if t["doc_id"] in superseded_ids),
                         active_contracts[0])

    tasks = [
        {"task_id": "D1", "kind": "contract_review", "user": "auditor",
         "scope": {"sources": ["contracts"]},
         "question": "Compare indemnification and termination terms across all active vendor contracts. "
                     "List the median indemnity cap, all outlier caps, every contract missing an "
                     "indemnification cap, and every contract missing a termination clause.",
         "expected": {"count": len(active_contracts), "median_cap": median, "outliers": outliers,
                      "missing_termination": missing_term, "missing_indemnity": missing_indem}},
        {"task_id": "D2", "kind": "compliance_gap", "user": "auditor",
         "scope": {"sources": ["policies"]},
         "params": {"controls": CONTROLS},
         "question": "Map every policy document to the control framework and list all controls "
                     "that no policy covers.",
         "expected": {"missing": sorted({c for v in missing_controls.values() for c in v}),
                      "missing_by_jurisdiction": missing_controls}},
        {"task_id": "D3", "kind": "log_sweep", "user": "auditor",
         "scope": {"sources": ["logs"]},
         "question": "Count every error event in the ticket and log corpus, group by service, "
                     "and report the monthly trend.",
         "expected": {"total": total_logs, "counts": log_counts,
                      "by_month": counts_by_service_month}},
        {"task_id": "D4", "kind": "codescan", "user": "auditor",
         "scope": {"sources": ["code"]},
         "question": "Find all deprecated API usage across the monorepo. Report counts by API "
                     "and by repository.",
         "expected": {"counts": code_counts, "by_repo": code_by_repo}},
        {"task_id": "D5", "kind": "lookup", "user": "auditor",
         "scope": {"sources": ["contracts"]},
         "question": f"What termination notice does {lookup_truth['doc_id']} require?",
         "expected": {"doc_id": lookup_truth["doc_id"],
                      "termination_days": lookup_truth["termination_days"]}},
        {"task_id": "D6", "kind": "aggregation", "user": "auditor",
         "scope": {"sources": ["logs"]},
         "params": {"pattern": r"\[ERROR:[A-Z0-9_]+\]", "group_regex": r"service=([A-Za-z0-9_-]+)"},
         "question": "How many error events did service alpha log in total?",
         "expected": {"total": total_logs, "alpha": log_counts["alpha"]}},
        {"task_id": "D7", "kind": "version", "user": "auditor",
         "scope": {"sources": ["contracts"], "doc_ids": [version_truth["doc_id"]]},
         "params": {"pattern": r"\[CLAUSE:INDEMNITY_CAP=([^\]]+)\]"},
         "question": f"What is the effective indemnity cap for {version_truth['doc_id']} "
                     "after all amendments?",
         "expected": {"doc_id": version_truth["doc_id"], "cap": version_truth["cap"]}},
    ]

    truth = {
        "seed": seed,
        "generated_at": "2026-12-12",
        "note": "Synthetic data. Truth computed by the generator, not by a model.",
        "documents": len(docs),
        "unique_documents": len({d.doc_id for d in docs}),
        "contracts": {"count": len(active_contracts), "median_cap": median,
                      "outliers": outliers, "missing_termination": missing_term,
                      "missing_indemnity": missing_indem, "amended": amended,
                      "caps": {t["doc_id"]: t["cap"] for t in active_contracts}},
        "compliance": {"controls": CONTROLS, "missing_by_jurisdiction": missing_controls,
                       "missing_all": sorted({c for v in missing_controls.values() for c in v})},
        "logs": {"total": total_logs, "counts": log_counts, "by_month": counts_by_service_month},
        "code": {"counts": code_counts, "by_repo": code_by_repo},
        "filings": {"total_revenue": {t["doc_id"]: t["total_revenue"] for t in filing_truth}},
        "tasks": tasks,
    }
    return CorpusBundle(docs=docs, truth=truth)


def task_by_id(bundle: CorpusBundle, task_id: str) -> dict[str, Any]:
    for t in bundle.truth["tasks"]:
        if t["task_id"] == task_id:
            return t
    raise KeyError(task_id)
