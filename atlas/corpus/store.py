"""SQLite-backed document store with versions, entitlements, chunks and audit."""
from __future__ import annotations

import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Any, Iterator

from atlas.corpus.parse import Chunk, ParsedDoc, chunk_document, parse_document
from atlas.util import json_dumps, json_loads, now_iso, sha256

SCHEMA = """
CREATE TABLE IF NOT EXISTS documents (
  doc_id TEXT NOT NULL, version TEXT NOT NULL, title TEXT NOT NULL,
  source TEXT NOT NULL, path TEXT NOT NULL, acl TEXT NOT NULL,
  content_hash TEXT NOT NULL, effective_date TEXT, status TEXT DEFAULT 'active',
  superseded_by TEXT, text TEXT NOT NULL, structure TEXT NOT NULL, meta TEXT NOT NULL,
  PRIMARY KEY (doc_id, version)
);
CREATE TABLE IF NOT EXISTS chunks (
  doc_id TEXT NOT NULL, version TEXT NOT NULL, ordinal INTEGER NOT NULL,
  start INTEGER NOT NULL, "end" INTEGER NOT NULL, text TEXT NOT NULL, heading TEXT NOT NULL,
  PRIMARY KEY (doc_id, version, ordinal)
);
CREATE TABLE IF NOT EXISTS users (
  user_id TEXT PRIMARY KEY, groups TEXT NOT NULL, tenant TEXT NOT NULL DEFAULT 'default'
);
CREATE TABLE IF NOT EXISTS audit (
  id INTEGER PRIMARY KEY AUTOINCREMENT, ts TEXT NOT NULL, user_id TEXT NOT NULL,
  run_id TEXT NOT NULL, action TEXT NOT NULL, target TEXT NOT NULL,
  allowed INTEGER NOT NULL, detail TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS gate_results (
  model TEXT NOT NULL, template TEXT NOT NULL, ts TEXT NOT NULL,
  passed INTEGER NOT NULL, score REAL NOT NULL, baseline REAL NOT NULL,
  margin REAL NOT NULL, detail TEXT NOT NULL, PRIMARY KEY (model, template)
);
CREATE TABLE IF NOT EXISTS jobs (
  job_id TEXT PRIMARY KEY, created TEXT NOT NULL, updated TEXT NOT NULL,
  user_id TEXT NOT NULL, status TEXT NOT NULL, request TEXT NOT NULL,
  result TEXT, error TEXT, cancel INTEGER DEFAULT 0
);
"""

WRITE_LOCK = threading.RLock()


@dataclass
class DocRow:
    doc_id: str
    version: str
    title: str
    source: str
    path: str
    acl: list[str]
    content_hash: str
    effective_date: str | None
    status: str
    superseded_by: str | None
    text: str
    structure: dict[str, Any]
    meta: dict[str, Any]

    def summary(self) -> dict[str, Any]:
        return {
            "doc_id": self.doc_id, "version": self.version, "title": self.title,
            "source": self.source, "path": self.path, "effective_date": self.effective_date,
            "status": self.status, "superseded_by": self.superseded_by,
            "content_hash": self.content_hash, "chars": len(self.text),
        }


class Store:
    def __init__(self, path: str):
        self.path = path
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA journal_mode=WAL")
        self.conn.execute("PRAGMA foreign_keys=ON")
        with WRITE_LOCK:
            self.conn.executescript(SCHEMA)
            self.conn.commit()

    @contextmanager
    def tx(self) -> Iterator[sqlite3.Connection]:
        with WRITE_LOCK:
            try:
                yield self.conn
                self.conn.commit()
            except Exception:
                self.conn.rollback()
                raise

    # ---- ingest -----------------------------------------------------------
    def upsert_user(self, user_id: str, groups: list[str], tenant: str = "default") -> None:
        with self.tx() as c:
            c.execute("INSERT INTO users(user_id, groups, tenant) VALUES(?,?,?) "
                      "ON CONFLICT(user_id) DO UPDATE SET groups=excluded.groups, tenant=excluded.tenant",
                      (user_id, json_dumps(groups), tenant))

    def add_document(self, *, doc_id: str, version: str, title: str, source: str,
                     path: str, acl: list[str], text: str, effective_date: str | None = None,
                     status: str = "active", superseded_by: str | None = None,
                     meta: dict[str, Any] | None = None) -> DocRow:
        parsed: ParsedDoc = parse_document(text)
        structure = {"sections": parsed.outline(), "tables": parsed.tables,
                     "markers": parsed.markers}
        content_hash = sha256(text)
        with self.tx() as c:
            c.execute(
                "INSERT OR REPLACE INTO documents(doc_id,version,title,source,path,acl,"
                "content_hash,effective_date,status,superseded_by,text,structure,meta) "
                "VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (doc_id, version, title, source, path, json_dumps(acl), content_hash,
                 effective_date, status, superseded_by, text, json_dumps(structure),
                 json_dumps(meta or {})))
            c.execute("DELETE FROM chunks WHERE doc_id=? AND version=?", (doc_id, version))
            rows = [(doc_id, version, ch.ordinal, ch.start, ch.end, ch.text, ch.heading)
                    for ch in chunk_document(parsed)]
            c.executemany('INSERT INTO chunks(doc_id,version,ordinal,start,"end",text,heading) '
                          "VALUES(?,?,?,?,?,?,?)", rows)
        return DocRow(doc_id, version, title, source, path, acl, content_hash,
                      effective_date, status, superseded_by, text, structure, meta or {})

    def retract_document(self, doc_id: str, version: str, superseded_by: str | None = None) -> None:
        with self.tx() as c:
            c.execute("UPDATE documents SET status='superseded', superseded_by=? "
                      "WHERE doc_id=? AND version=?", (superseded_by, doc_id, version))

    # ---- read -------------------------------------------------------------
    def groups_for(self, user_id: str) -> list[str]:
        with WRITE_LOCK:
            row = self.conn.execute("SELECT groups FROM users WHERE user_id=?", (user_id,)).fetchone()
        return json_loads(row["groups"], []) if row else []

    def get(self, doc_id: str, version: str | None = None) -> DocRow | None:
        with WRITE_LOCK:
            if version:
                row = self.conn.execute("SELECT * FROM documents WHERE doc_id=? AND version=?",
                                        (doc_id, version)).fetchone()
            else:
                row = self.conn.execute(
                    "SELECT * FROM documents WHERE doc_id=? ORDER BY "
                    "CASE status WHEN 'active' THEN 0 ELSE 1 END, effective_date DESC LIMIT 1",
                    (doc_id,)).fetchone()
        return self._row(row) if row else None

    def all_documents(self, include_superseded: bool = True) -> list[DocRow]:
        q = "SELECT * FROM documents"
        if not include_superseded:
            q += " WHERE status='active'"
        with WRITE_LOCK:
            rows = self.conn.execute(q + " ORDER BY doc_id, version").fetchall()
        return [self._row(r) for r in rows]

    def chunks_for(self, doc_id: str, version: str) -> list[dict[str, Any]]:
        with WRITE_LOCK:
            rows = self.conn.execute(
                'SELECT ordinal,start,"end",text,heading FROM chunks WHERE doc_id=? AND version=? '
                "ORDER BY ordinal", (doc_id, version)).fetchall()
        return [dict(r) for r in rows]

    def all_chunks(self) -> list[dict[str, Any]]:
        with WRITE_LOCK:
            rows = self.conn.execute(
                'SELECT c.doc_id,c.version,c.ordinal,c.start,c."end",c.text,c.heading,'
                "d.acl,d.source,d.path,d.title,d.status,d.superseded_by FROM chunks c "
                "JOIN documents d ON d.doc_id=c.doc_id AND d.version=c.version "
                "ORDER BY c.doc_id,c.version,c.ordinal").fetchall()
        out = []
        for r in rows:
            d = dict(r)
            d["acl"] = json_loads(d["acl"], [])
            out.append(d)
        return out

    def count(self) -> dict[str, int]:
        with WRITE_LOCK:
            docs = self.conn.execute("SELECT COUNT(*) n FROM documents").fetchone()["n"]
            active = self.conn.execute("SELECT COUNT(*) n FROM documents WHERE status='active'").fetchone()["n"]
            chars = self.conn.execute("SELECT COALESCE(SUM(LENGTH(text)),0) n FROM documents").fetchone()["n"]
        return {"documents": docs, "active": active, "chars": chars}

    def can_access(self, user_id: str, doc: DocRow) -> bool:
        groups = set(self.groups_for(user_id))
        return bool(groups & set(doc.acl)) or "admin" in groups

    # ---- audit ------------------------------------------------------------
    def audit(self, user_id: str, run_id: str, action: str, target: str,
              allowed: bool, detail: str = "") -> None:
        with self.tx() as c:
            c.execute("INSERT INTO audit(ts,user_id,run_id,action,target,allowed,detail) "
                      "VALUES(?,?,?,?,?,?,?)",
                      (now_iso(), user_id, run_id, action, target, 1 if allowed else 0,
                       detail[:2000]))

    def audit_rows(self, run_id: str | None = None, limit: int = 500) -> list[dict[str, Any]]:
        q = "SELECT * FROM audit"
        args: tuple[Any, ...] = ()
        if run_id:
            q += " WHERE run_id=?"
            args = (run_id,)
        with WRITE_LOCK:
            rows = self.conn.execute(q + " ORDER BY id DESC LIMIT ?", args + (limit,)).fetchall()
        return [dict(r) for r in rows]

    # ---- gate -------------------------------------------------------------
    def save_gate(self, model: str, template: str, passed: bool, score: float,
                  baseline: float, margin: float, detail: dict[str, Any]) -> None:
        with self.tx() as c:
            c.execute("INSERT OR REPLACE INTO gate_results(model,template,ts,passed,score,"
                      "baseline,margin,detail) VALUES(?,?,?,?,?,?,?,?)",
                      (model, template, now_iso(), 1 if passed else 0, score, baseline,
                       margin, json_dumps(detail)))

    def get_gate(self, model: str, template: str) -> dict[str, Any] | None:
        with WRITE_LOCK:
            row = self.conn.execute("SELECT * FROM gate_results WHERE model=? AND template=?",
                                    (model, template)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["passed"] = bool(d["passed"])
        d["detail"] = json_loads(d["detail"], {})
        return d

    # ---- jobs -------------------------------------------------------------
    def save_job(self, job_id: str, user_id: str, status: str, request: dict[str, Any],
                 result: dict[str, Any] | None = None, error: str | None = None) -> None:
        with self.tx() as c:
            c.execute("INSERT INTO jobs(job_id,created,updated,user_id,status,request,result,error) "
                      "VALUES(?,?,?,?,?,?,?,?) ON CONFLICT(job_id) DO UPDATE SET "
                      "updated=excluded.updated,status=excluded.status,result=excluded.result,"
                      "error=excluded.error",
                      (job_id, now_iso(), now_iso(), user_id, status, json_dumps(request),
                       json_dumps(result) if result is not None else None, error))

    def get_job(self, job_id: str) -> dict[str, Any] | None:
        with WRITE_LOCK:
            row = self.conn.execute("SELECT * FROM jobs WHERE job_id=?", (job_id,)).fetchone()
        if not row:
            return None
        d = dict(row)
        d["request"] = json_loads(d["request"], {})
        d["result"] = json_loads(d["result"], None)
        d["cancel"] = bool(d["cancel"])
        return d

    @staticmethod
    def _row(row: sqlite3.Row) -> DocRow:
        return DocRow(
            doc_id=row["doc_id"], version=row["version"], title=row["title"],
            source=row["source"], path=row["path"], acl=json_loads(row["acl"], []),
            content_hash=row["content_hash"], effective_date=row["effective_date"],
            status=row["status"], superseded_by=row["superseded_by"], text=row["text"],
            structure=json_loads(row["structure"], {}), meta=json_loads(row["meta"], {}))
