"""Build the demo database from the seeded generator."""
from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from atlas.corpus.index import Retriever
from atlas.corpus.store import Store
from atlas.util import write_json
from eval.corpus_gen import CorpusBundle, generate

USERS = {
    "admin": ["admin", "legal", "finance", "compliance", "support", "ops", "engineering", "procurement"],
    "auditor": ["legal", "finance", "compliance", "support", "ops", "engineering"],
    "alice": ["legal", "finance", "compliance"],
    "bob": ["procurement"],
    "carol": ["support", "ops"],
    "dave": ["engineering"],
}


def seed(db_path: str, truth_path: str, reset: bool = False, seed: int = 7) -> CorpusBundle:
    db = Path(db_path)
    if reset and db.exists():
        for suffix in ("", "-wal", "-shm"):
            p = Path(str(db) + suffix)
            if p.exists():
                p.unlink()
    db.parent.mkdir(parents=True, exist_ok=True)
    bundle = generate(seed=seed)
    store = Store(str(db))
    for user, groups in USERS.items():
        store.upsert_user(user, groups)
    for doc in bundle.docs:
        store.add_document(doc_id=doc.doc_id, version=doc.version, title=doc.title,
                           source=doc.source, path=doc.path, acl=doc.acl, text=doc.text,
                           effective_date=doc.effective_date, status=doc.status,
                           superseded_by=doc.superseded_by, meta=doc.meta)
    truth = bundle.truth
    truth["db_stats"] = store.count()
    write_json(truth_path, truth)
    Retriever(store).build()
    return bundle


def load_truth(path: str) -> dict[str, Any]:
    return json.loads(Path(path).read_text(encoding="utf-8"))
