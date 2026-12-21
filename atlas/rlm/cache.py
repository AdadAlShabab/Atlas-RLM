"""Sub-call cache keyed by model + prompt hash + context hash.

Context is normally a document slice, so this is effectively keyed by document
version + prompt + model, as required. Stored in the main SQLite database.
"""
from __future__ import annotations

import sqlite3
import threading

from atlas.util import sha256

SCHEMA = """
CREATE TABLE IF NOT EXISTS subcall_cache (
  key TEXT PRIMARY KEY, ts TEXT NOT NULL, model TEXT NOT NULL,
  text TEXT NOT NULL, input_tokens INTEGER, output_tokens INTEGER,
  cost_usd REAL, hits INTEGER DEFAULT 0
);
"""


class SubCallCache:
    def __init__(self, conn: sqlite3.Connection, enabled: bool = True):
        self.conn = conn
        self.enabled = enabled
        self.lock = threading.Lock()
        with self.lock:
            self.conn.execute(SCHEMA)
            self.conn.commit()
        self.hits = 0
        self.misses = 0

    @staticmethod
    def key(model: str, prompt: str, context: str | None) -> str:
        return sha256(model + "\x00" + prompt + "\x00" + (context or ""))[:40]

    def get(self, model: str, prompt: str, context: str | None):
        if not self.enabled:
            return None
        k = self.key(model, prompt, context)
        with self.lock:
            row = self.conn.execute("SELECT text,input_tokens,output_tokens FROM subcall_cache "
                                    "WHERE key=?", (k,)).fetchone()
            if row:
                self.conn.execute("UPDATE subcall_cache SET hits=hits+1 WHERE key=?", (k,))
                self.conn.commit()
                self.hits += 1
                return {"text": row[0], "input_tokens": row[1], "output_tokens": row[2]}
        self.misses += 1
        return None

    def put(self, model: str, prompt: str, context: str | None, text: str,
            input_tokens: int, output_tokens: int, cost: float) -> None:
        if not self.enabled:
            return
        with self.lock:
            self.conn.execute(
                "INSERT OR REPLACE INTO subcall_cache(key,ts,model,text,input_tokens,"
                "output_tokens,cost_usd) VALUES(?,datetime('now'),?,?,?,?,?)",
                (self.key(model, prompt, context), model, text, input_tokens, output_tokens, cost))
            self.conn.commit()

    def stats(self) -> dict[str, float]:
        total = self.hits + self.misses
        return {"hits": self.hits, "misses": self.misses,
                "hit_rate": round(self.hits / total, 4) if total else 0.0}
