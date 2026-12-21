from __future__ import annotations

from dataclasses import replace
from pathlib import Path

import pytest

from atlas.config import CONFIG
from atlas.corpus.index import Retriever
from atlas.corpus.store import Store
from atlas.demo.seed import USERS
from eval.corpus_gen import generate


@pytest.fixture()
def env(tmp_path: Path):
    db = tmp_path / "atlas.db"
    bundle = generate(seed=3, contracts=14, policies=5, logs=12, code=5, filings=2)
    store = Store(str(db))
    for user, groups in USERS.items():
        store.upsert_user(user, groups)
    for doc in bundle.docs:
        store.add_document(doc_id=doc.doc_id, version=doc.version, title=doc.title,
                           source=doc.source, path=doc.path, acl=doc.acl, text=doc.text,
                           effective_date=doc.effective_date, status=doc.status,
                           superseded_by=doc.superseded_by, meta=doc.meta)
    config = replace(CONFIG, db_path=str(db), runs_dir=str(tmp_path / "runs"),
                     max_iterations=6, max_sub_calls=30, default_budget_usd=1.0,
                     wall_clock_s=60, sandbox_timeout_s=5, cache_enabled=True)
    config.ensure_dirs()
    retriever = Retriever(store)
    retriever.build()
    return {"store": store, "bundle": bundle, "config": config, "retriever": retriever,
            "tmp": tmp_path}


@pytest.fixture()
def full_env(tmp_path: Path):
    """The 206-document corpus, for tests that need real task coverage."""
    db = tmp_path / "full.db"
    bundle = generate(seed=7, contracts=100, policies=24, logs=36, code=36, filings=10)
    store = Store(str(db))
    for user, groups in USERS.items():
        store.upsert_user(user, groups)
    for doc in bundle.docs:
        store.add_document(doc_id=doc.doc_id, version=doc.version, title=doc.title,
                           source=doc.source, path=doc.path, acl=doc.acl, text=doc.text,
                           effective_date=doc.effective_date, status=doc.status,
                           superseded_by=doc.superseded_by, meta=doc.meta)
    config = replace(CONFIG, db_path=str(db), runs_dir=str(tmp_path / "runs"),
                     max_iterations=12, max_sub_calls=60, default_budget_usd=1.0,
                     wall_clock_s=300, sandbox_timeout_s=20, cache_enabled=True)
    config.ensure_dirs()
    retriever = Retriever(store)
    retriever.build()
    return {"store": store, "bundle": bundle, "config": config, "retriever": retriever,
            "tmp": tmp_path}
