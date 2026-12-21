"""Connectors. Incremental sync uses content hashes and explicit version ids.

Files and Git work with no extra packages. S3 needs boto3 and Confluence needs
an API token; both are optional and fail with a clear message.
"""
from __future__ import annotations

import fnmatch
import hashlib
import subprocess
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterator

from atlas.corpus.store import Store


@dataclass
class ConnectorDoc:
    doc_id: str
    version: str
    title: str
    source: str
    path: str
    acl: list[str]
    text: str
    effective_date: str | None = None
    meta: dict[str, Any] | None = None


class Connector:
    source = "base"

    def iter_documents(self) -> Iterator[ConnectorDoc]:
        raise NotImplementedError


class FileConnector(Connector):
    source = "files"

    def __init__(self, root: str, acl: list[str], patterns: tuple[str, ...] = ("*.md", "*.txt", "*.html")):
        self.root = Path(root)
        self.acl = acl
        self.patterns = patterns

    def iter_documents(self) -> Iterator[ConnectorDoc]:
        for path in sorted(self.root.rglob("*")):
            if not path.is_file():
                continue
            if not any(fnmatch.fnmatch(path.name, p) for p in self.patterns):
                continue
            text = path.read_text(encoding="utf-8", errors="replace")
            rel = path.relative_to(self.root).as_posix()
            digest = hashlib.sha256(text.encode()).hexdigest()[:12]
            yield ConnectorDoc(f"FILE-{rel}", digest, path.stem, self.source, rel,
                               self.acl, text, meta={"mtime": path.stat().st_mtime})


class GitConnector(Connector):
    """Reads tracked files from a local clone. Version = blob hash."""

    source = "git"

    def __init__(self, repo: str, acl: list[str], subdir: str = "",
                 patterns: tuple[str, ...] = ("*.md", "*.py", "*.ts", "*.tsx", "*.js")):
        self.repo = Path(repo)
        self.acl = acl
        self.subdir = subdir
        self.patterns = patterns

    def iter_documents(self) -> Iterator[ConnectorDoc]:
        out = subprocess.run(["git", "-C", str(self.repo), "ls-files"], capture_output=True,
                             text=True, timeout=60)
        if out.returncode != 0:
            raise RuntimeError(f"git ls-files failed: {out.stderr.strip()}")
        for rel in out.stdout.splitlines():
            if self.subdir and not rel.startswith(self.subdir):
                continue
            if not any(fnmatch.fnmatch(Path(rel).name, p) for p in self.patterns):
                continue
            blob = subprocess.run(["git", "-C", str(self.repo), "rev-parse", f"HEAD:{rel}"],
                                  capture_output=True, text=True)
            text = subprocess.run(["git", "-C", str(self.repo), "show", f"HEAD:{rel}"],
                                  capture_output=True, text=True, errors="replace").stdout
            version = blob.stdout.strip()[:12] or "worktree"
            yield ConnectorDoc(f"GIT-{rel}", version, Path(rel).name, self.source, rel,
                               self.acl, text)


class S3Connector(Connector):
    """S3/MinIO prefix connector. Requires boto3 and credentials from the environment."""

    source = "s3"

    def __init__(self, bucket: str, prefix: str, acl: list[str], endpoint_url: str | None = None):
        self.bucket, self.prefix, self.acl = bucket, prefix, acl
        self.endpoint_url = endpoint_url

    def iter_documents(self) -> Iterator[ConnectorDoc]:
        try:
            import boto3  # type: ignore
        except ImportError as exc:
            raise RuntimeError("S3Connector needs boto3: pip install boto3") from exc
        client = boto3.client("s3", endpoint_url=self.endpoint_url)
        paginator = client.get_paginator("list_objects_v2")
        for page in paginator.paginate(Bucket=self.bucket, Prefix=self.prefix):
            for obj in page.get("Contents", []):
                key = obj["Key"]
                body = client.get_object(Bucket=self.bucket, Key=key)["Body"].read()
                text = body.decode("utf-8", errors="replace")
                yield ConnectorDoc(f"S3-{key}", obj["ETag"].strip('"')[:12], Path(key).stem,
                                   self.source, key, self.acl, text,
                                   meta={"last_modified": str(obj.get("LastModified"))})


class ConfluenceConnector(Connector):
    """Minimal Confluence Cloud reader. Token and base URL come from env vars."""

    source = "confluence"

    def __init__(self, base_url: str, space: str, acl: list[str], token: str):
        self.base_url, self.space, self.acl, self.token = base_url.rstrip("/"), space, acl, token

    def iter_documents(self) -> Iterator[ConnectorDoc]:
        import httpx
        headers = {"Authorization": f"Bearer {self.token}", "Accept": "application/json"}
        start = 0
        while True:
            r = httpx.get(f"{self.base_url}/wiki/rest/api/content",
                          params={"spaceKey": self.space, "expand": "body.storage,version",
                                  "limit": 50, "start": start},
                          headers=headers, timeout=60)
            r.raise_for_status()
            data = r.json()
            for page in data.get("results", []):
                html = page.get("body", {}).get("storage", {}).get("value", "")
                yield ConnectorDoc(f"CONF-{page['id']}", str(page["version"]["number"]),
                                   page["title"], self.source, page["id"], self.acl, html,
                                   meta={"url": f"{self.base_url}/wiki{page['_links']['webui']}"})
            if data.get("size", 0) < 50:
                break
            start += 50


def sync_connector(store: Store, connector: Connector, dry_run: bool = False) -> dict[str, Any]:
    """Incremental sync: skip unchanged, write new version, retract superseded."""
    added = updated = unchanged = 0
    for doc in connector.iter_documents():
        prior = store.get(doc.doc_id)
        if prior and prior.content_hash == hashlib.sha256(doc.text.encode()).hexdigest():
            unchanged += 1
            continue
        if dry_run:
            added += 1
            continue
        if prior:
            updated += 1
            store.retract_document(prior.doc_id, prior.version, superseded_by=doc.version)
        else:
            added += 1
        store.add_document(doc_id=doc.doc_id, version=doc.version, title=doc.title,
                           source=doc.source, path=doc.path, acl=doc.acl, text=doc.text,
                           effective_date=doc.effective_date, meta=doc.meta)
    return {"source": connector.source, "added": added, "updated": updated,
            "unchanged": unchanged, "dry_run": dry_run}
