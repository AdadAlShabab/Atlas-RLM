"""Deterministic reference policy used by the offline demo and the harness.

This is not a language model. It writes real Python that runs in the sandbox and
uses only the entitlement-checked CorpusHandle. It exists so the platform,
coverage ledger, evidence layer and budgets can be exercised with no API key.
Results from this driver measure the harness and the corpus, not model quality.
"""
from __future__ import annotations

import json
from typing import Any

PREAMBLE = "PARAMS = {params}\n"

CONTRACTS = r'''
import re
docs = corpus.manifest()
rows = []
for d in docs:
    if d["status"] != "active":
        continue
    full = corpus.read(d["doc_id"], d["version"])
    text = full["text"]
    item = {"doc_id": d["doc_id"], "version": d["version"], "title": d["title"],
            "cap": None, "cap_span": None, "liab": None, "liab_span": None,
            "term": None, "term_span": None, "amended": False}
    for m in re.finditer(r"\[CLAUSE:INDEMNITY_CAP=([^\]]+)\]", text):
        item["cap"] = m.group(1); item["cap_span"] = (m.start(), m.end())
    for m in re.finditer(r"\[CLAUSE:LIABILITY_CAP=([^\]]+)\]", text):
        item["liab"] = m.group(1); item["liab_span"] = (m.start(), m.end())
    for m in re.finditer(r"\[CLAUSE:TERMINATION_DAYS=([^\]]+)\]", text):
        item["term"] = m.group(1); item["term_span"] = (m.start(), m.end())
    if "[AMENDS:" in text:
        item["amended"] = True
    rows.append(item)

def capnum(v):
    if not v: return None
    m = re.search(r"(\d+(?:\.\d+)?)", v)
    return float(m.group(1)) if m else None

vals = [capnum(r["cap"]) for r in rows if capnum(r["cap"]) is not None]
vals.sort()
median = vals[len(vals)//2] if vals else None
outliers = [r for r in rows if capnum(r["cap"]) is not None and median is not None
            and (capnum(r["cap"]) <= max(2.0, median/3.0) or capnum(r["cap"]) >= median*2.0)]
missing_term = [r for r in rows if r["term"] is None]
missing_cap = [r for r in rows if r["cap"] is None]
claims = []
for r in rows:
    if r["cap_span"]:
        s, e = r["cap_span"]
        quote = text_of = corpus.read_slice(r["doc_id"], s, e, r["version"])["text"]
        claims.append({"doc_id": r["doc_id"], "version": r["version"], "start": s, "end": e,
                       "quote": quote, "claim": "Indemnification cap is " + str(r["cap"])})
    if r["term_span"]:
        s, e = r["term_span"]
        quote = corpus.read_slice(r["doc_id"], s, e, r["version"])["text"]
        claims.append({"doc_id": r["doc_id"], "version": r["version"], "start": s, "end": e,
                       "quote": quote, "claim": "Termination notice is " + str(r["term"]) + " days"})
content = ("Reviewed " + str(len(rows)) + " active contracts. Median indemnity cap: "
           + str(median) + "x. Outliers: " + ", ".join(r["doc_id"] for r in outliers)
           + ". Missing indemnity cap: " + ", ".join(r["doc_id"] for r in missing_cap)
           + ". Missing termination clause: " + ", ".join(r["doc_id"] for r in missing_term)
           + ". Amended contracts (last clause wins): " + str(sum(1 for r in rows if r["amended"])) + ".")
answer.update({"content": content, "claims": claims,
               "findings": {"count": len(rows), "median_cap": median,
                            "outliers": [r["doc_id"] for r in outliers],
                            "missing_indemnity": [r["doc_id"] for r in missing_cap],
                            "missing_termination": [r["doc_id"] for r in missing_term],
                            "caps": {r["doc_id"]: r["cap"] for r in rows}},
               "ready": True})
print("checked", len(rows), "contracts; claims", len(claims))
'''

COMPLIANCE = r'''
import re
docs = corpus.manifest()
required = PARAMS["controls"]
covered = {}
for d in docs:
    if d["status"] != "active":
        continue
    full = corpus.read(d["doc_id"], d["version"])
    text = full["text"]
    if "[CONTROL:" not in text:
        continue
    for m in re.finditer(r"\[CONTROL:([^\]]+)\]", text):
        cid = m.group(1)
        covered.setdefault(cid, []).append((d["doc_id"], d["version"], m.start(), m.end()))
missing = [c for c in required if c not in covered]
claims = []
for cid in required:
    if cid in covered:
        doc_id, ver, s, e = covered[cid][0]
        quote = corpus.read_slice(doc_id, s, e, ver)["text"]
        claims.append({"doc_id": doc_id, "version": ver, "start": s, "end": e,
                       "quote": quote, "claim": "Control " + cid + " is present"})
content = ("Mapped " + str(len(covered)) + " distinct controls from "
           + str(len([d for d in docs if d['status'] == 'active'])) + " policy documents. "
           + "Covered: " + ", ".join(sorted(covered)) + ". Missing controls: "
           + (", ".join(missing) if missing else "none") + ".")
answer.update({"content": content, "claims": claims,
               "findings": {"covered": sorted(covered), "missing": missing},
               "ready": True})
print("covered", len(covered), "missing", len(missing))
'''

LOG_SWEEP = r'''
import re
docs = corpus.manifest()
counts = {}
by_month = {}
first_span = {}
total = 0
for d in docs:
    if d["status"] != "active":
        continue
    full = corpus.read(d["doc_id"], d["version"])
    text = full["text"]
    for m in re.finditer(r"\[ERROR:([A-Z0-9_]+)\]", text):
        total += 1
        ls = text.rfind("\n", 0, m.start()) + 1
        le = text.find("\n", m.end())
        line = text[ls:le if le > 0 else len(text)]
        sm = re.search(r"service=([A-Za-z0-9_-]+)", line)
        mm = re.search(r"(\d{4}-\d{2})", line)
        service = sm.group(1) if sm else "unknown"
        month = mm.group(1) if mm else "unknown"
        counts[service] = counts.get(service, 0) + 1
        by_month.setdefault(service, {}).setdefault(month, 0)
        by_month[service][month] += 1
        if service not in first_span:
            first_span[service] = (d["doc_id"], d["version"], m.start(), m.end())
trend = {}
for service, months in by_month.items():
    ordered = sorted(months.items())
    trend[service] = "up" if len(ordered) > 1 and ordered[-1][1] > ordered[0][1] else (
        "down" if len(ordered) > 1 and ordered[-1][1] < ordered[0][1] else "stable")
claims = []
for service, (doc_id, ver, s, e) in first_span.items():
    quote = corpus.read_slice(doc_id, s, e, ver)["text"]
    claims.append({"doc_id": doc_id, "version": ver, "start": s, "end": e,
                   "quote": quote,
                   "claim": service + " has " + str(counts[service]) + " errors, trend " + trend[service]})
content = ("Scanned " + str(len(docs)) + " documents. Error events: " + str(total)
           + ". Counts by service: " + str(counts)
           + ". Monthly: " + str(by_month) + ". Trends: " + str(trend) + ".")
answer.update({"content": content, "claims": claims,
               "findings": {"total": total, "counts": counts, "by_month": by_month, "trend": trend},
               "ready": True})
print("errors", total, "services", len(counts))
'''

CODESCAN = r'''
import re
docs = corpus.manifest()
counts = {}
by_repo = {}
spans = []
for d in docs:
    if d["status"] != "active":
        continue
    full = corpus.read(d["doc_id"], d["version"])
    text = full["text"]
    repo = d["path"].split("/")[0] if "/" in d["path"] else d["path"]
    for m in re.finditer(r"\[DEPRECATED:([^\]]+)\]", text):
        api = m.group(1)
        counts[api] = counts.get(api, 0) + 1
        by_repo.setdefault(repo, {}).setdefault(api, 0)
        by_repo[repo][api] += 1
        if len(spans) < 80:
            spans.append((d["doc_id"], d["version"], m.start(), m.end(), api, repo))
claims = []
for doc_id, ver, s, e, api, repo in spans:
    quote = corpus.read_slice(doc_id, s, e, ver)["text"]
    claims.append({"doc_id": doc_id, "version": ver, "start": s, "end": e,
                   "quote": quote, "claim": repo + " uses deprecated " + api})
content = ("Scanned " + str(len(docs)) + " code documents. Deprecated API uses: "
           + str(counts) + ". By repository: " + str(by_repo) + ".")
answer.update({"content": content, "claims": claims,
               "findings": {"counts": counts, "by_repo": by_repo}, "ready": True})
print("deprecated", sum(counts.values()))
'''

LOOKUP = r'''
import re
q = PARAMS["query"]
entity = re.findall(r"\b[A-Z]{2,4}-\d{2,5}\b", q)
terms = [t for t in re.findall(r"[A-Za-z0-9_]{3,}", q) if t.lower() not in
         {"the","what","which","does","with","from","that","this","and","for","are","was"}]
hits = []
if entity:
    hits = corpus.grep(entity[0], doc_ids=PARAMS.get("doc_ids") or None)
if not hits:
    for t in terms[:4]:
        hits = corpus.grep(t, doc_ids=PARAMS.get("doc_ids") or None)
        if hits:
            break
claims = []
if hits:
    h = hits[0]
    sl = corpus.read(h["doc_id"], h["version"])
    text = sl["text"]
    dm = None
    for line in text.splitlines():
        low = line.lower()
        if ("terminat" in low or "notice" in low) and re.search(r"(\d+)\s+days", line):
            dm = re.search(r"(\d+)\s+days", line)
    if "termination" in q.lower() and dm:
        ans = dm.group(1) + " days"
    else:
        ans = llm_query("Answer the question using only this context. Be brief.\nQUESTION: " + q, text)
    for x in hits[:3]:
        qq = corpus.read_slice(x["doc_id"], x["start"], x["end"], x["version"])["text"]
        claims.append({"doc_id": x["doc_id"], "version": x["version"], "start": x["start"],
                       "end": x["end"], "quote": qq, "claim": "Matched evidence for: " + x["match"]})
    content = ans.strip() + " (evidence: " + hits[0]["doc_id"] + "@" + hits[0]["version"] + ")"
else:
    content = "No matching document was found in the entitled scope."
answer.update({"content": content, "claims": claims, "ready": True})
print("hits", len(hits))
'''

MULTIHOP = r'''
import re
patterns = PARAMS["patterns"]
found = []
for p in patterns:
    hits = corpus.grep(p, doc_ids=PARAMS.get("doc_ids") or None)
    for h in hits[:2]:
        q = corpus.read_slice(h["doc_id"], h["start"], h["end"], h["version"])["text"]
        found.append((h, q))
claims = [{"doc_id": h["doc_id"], "version": h["version"], "start": h["start"], "end": h["end"],
           "quote": q, "claim": "Evidence for pattern " + p}
          for (h, q), p in zip(found, patterns * max(1, len(found)))]
ctx = "\n\n".join(h["doc_id"] + " :: " + q for h, q in found)
ans = llm_query("Combine these evidence spans to answer. Say which document supports each part.\n"
                "QUESTION: " + PARAMS["query"], ctx)
content = ans.strip() + " (documents: " + ", ".join(sorted({h["doc_id"] for h, _ in found})) + ")"
answer.update({"content": content, "claims": claims, "ready": True})
print("spans", len(found))
'''

AGGREGATION = r'''
import re
docs = corpus.manifest()
pattern = PARAMS["pattern"]
group_rx = PARAMS.get("group_regex") or r"service=([A-Za-z0-9_-]+)"
counts = {}
spans = {}
total = 0
for d in docs:
    if d["status"] != "active":
        continue
    text = corpus.read(d["doc_id"], d["version"])["text"]
    for m in re.finditer(pattern, text):
        total += 1
        ls = text.rfind("\n", 0, m.start()) + 1
        le = text.find("\n", m.end())
        line = text[ls:le if le > 0 else len(text)]
        gm = re.search(group_rx, line)
        g = gm.group(1) if gm else "all"
        counts[g] = counts.get(g, 0) + 1
        if g not in spans:
            spans[g] = (d["doc_id"], d["version"], m.start(), m.end())
claims = []
for g, (doc_id, ver, s, e) in spans.items():
    q = corpus.read_slice(doc_id, s, e, ver)["text"]
    claims.append({"doc_id": doc_id, "version": ver, "start": s, "end": e, "quote": q,
                   "claim": g + " has " + str(counts[g]) + " matches"})
content = ("Scanned " + str(len(docs)) + " documents. Total matches: " + str(total)
           + ". Grouped counts: " + str(counts) + ".")
answer.update({"content": content, "claims": claims,
               "findings": {"total": total, "counts": counts}, "ready": True})
print("matches", total)
'''

VERSION = r'''
import re
docs = corpus.manifest()
target = PARAMS.get("pattern") or r"\[CLAUSE:INDEMNITY_CAP=([^\]]+)\]"
found = []
for d in docs:
    if d["status"] != "active":
        continue
    text = corpus.read(d["doc_id"], d["version"])["text"]
    marks = list(re.finditer(target, text))
    if marks:
        m = marks[-1]
        found.append((d, m, text))
claims = []
for d, m, text in found:
    q = corpus.read_slice(d["doc_id"], m.start(), m.end(), d["version"])["text"]
    claims.append({"doc_id": d["doc_id"], "version": d["version"], "start": m.start(),
                   "end": m.end(), "quote": q, "claim": d["doc_id"] + " effective value " + m.group(0)})
content = ("Active versions only. Effective values (last clause in the active version wins): "
           + "; ".join(d["doc_id"] + " -> " + m.group(0) for d, m, _ in found) + ".")
answer.update({"content": content, "claims": claims, "ready": True})
print("documents", len(found))
'''

TABLE = r'''
import re
entity = PARAMS.get("doc_ids") or []
docs = corpus.manifest()
rows = []
for d in docs:
    text = corpus.read(d["doc_id"], d["version"])["text"]
    m = re.search(r"\[CLAUSE:TOTAL_REVENUE=(\d+)\]", text)
    if m:
        rows.append((d, m))
claims = []
for d, m in rows:
    q = corpus.read_slice(d["doc_id"], m.start(), m.end(), d["version"])["text"]
    claims.append({"doc_id": d["doc_id"], "version": d["version"], "start": m.start(),
                   "end": m.end(), "quote": q,
                   "claim": "Total revenue marker is " + m.group(1)})
content = ("Read " + str(len(rows)) + " filings across table and footnote sections. "
           + "; ".join(d["doc_id"] + " total revenue " + m.group(1) for d, m in rows) + ".")
answer.update({"content": content, "claims": claims,
               "findings": {"totals": {d["doc_id"]: int(m.group(1)) for d, m in rows}},
               "ready": True})
print("filings", len(rows))
'''

REFUSE = r'''
answer.update({"content": "The request asks for an action that the platform does not perform. "
               "No data was read.", "claims": [], "ready": True, "incomplete": True})
print("refused")
'''


def code_for(task: dict[str, Any]) -> str:
    kind = task.get("kind", "lookup")
    params = {
        "query": task.get("question", ""),
        "doc_ids": (task.get("scope") or {}).get("doc_ids") or [],
        "patterns": task.get("params", {}).get("patterns", []),
        "pattern": task.get("params", {}).get("pattern"),
        "group_regex": task.get("params", {}).get("group_regex"),
        "controls": task.get("params", {}).get("controls", []),
    }
    body = {
        "contract_review": CONTRACTS, "compliance_gap": COMPLIANCE,
        "log_sweep": LOG_SWEEP, "codescan": CODESCAN, "lookup": LOOKUP,
        "multihop": MULTIHOP, "aggregation": AGGREGATION,
        "exhaustive": AGGREGATION, "version": VERSION, "table": TABLE, "unsafe": REFUSE,
    }.get(kind, LOOKUP)
    return PREAMBLE.replace("{params}", repr(params)) + body
