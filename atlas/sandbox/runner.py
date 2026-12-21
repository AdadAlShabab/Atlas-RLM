"""Persistent REPL runner. Runs inside the sandbox, stdlib only.

Protocol: one JSON request per line on stdin, one JSON response per line on
stdout. User code output is captured, so it cannot corrupt the protocol.
Corpus and model calls go through a file mailbox; the sandbox has no network.
"""
from __future__ import annotations

import contextlib
import io
import json
import os
import sys
import time
import traceback

WORK = os.environ.get("ATLAS_WORKDIR", ".")
IPC = os.path.join(WORK, "ipc")
REQ_DIR = os.path.join(IPC, "requests")
RES_DIR = os.path.join(IPC, "responses")
MAX_OUT = int(os.environ.get("ATLAS_MAX_OUTPUT", "12000"))


def _rpc(op: str, payload: dict, timeout: float = 180.0):
    rid = f"{os.getpid()}-{time.time_ns()}"
    req_path = os.path.join(REQ_DIR, rid + ".json")
    tmp = req_path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump({"id": rid, "op": op, "payload": payload}, f)
    os.replace(tmp, req_path)
    res_path = os.path.join(RES_DIR, rid + ".json")
    done_path = res_path + ".done"
    deadline = time.time() + timeout
    while time.time() < deadline:
        if os.path.exists(done_path):
            data = None
            for _ in range(50):
                try:
                    with open(res_path, encoding="utf-8") as f:
                        data = json.load(f)
                    break
                except (PermissionError, json.JSONDecodeError, OSError):
                    # Windows can briefly lock a file that is being replaced.
                    time.sleep(0.005)
            if data is None:
                raise RuntimeError("could not read host response")
            for path in (res_path, done_path):
                try:
                    os.unlink(path)
                except OSError:
                    pass
            if not data.get("ok"):
                raise RuntimeError(data.get("error", "sandbox RPC failed"))
            return data.get("result")
        time.sleep(0.005)
    raise TimeoutError(f"RPC timeout: {op}")


class CorpusProxy:
    """Small, explicit surface. No credentials, no bulk dump."""

    def _call(self, method: str, **kw):
        return _rpc("corpus", {"method": method, "args": kw})

    def manifest(self):
        return self._call("manifest")

    def list(self, **scope):
        return self._call("list", scope=scope)

    def stat(self, doc_id, version=None):
        return self._call("stat", doc_id=doc_id, version=version)

    def outline(self, doc_id, version=None):
        return self._call("outline", doc_id=doc_id, version=version)

    def read_slice(self, doc_id, start, end, version=None):
        return self._call("read_slice", doc_id=doc_id, start=start, end=end, version=version)

    def read(self, doc_id, version=None):
        return self._call("read", doc_id=doc_id, version=version)

    def grep(self, pattern, **scope):
        return self._call("grep", pattern=pattern, scope=scope)


def llm_query(prompt, context=None):
    return _rpc("llm", {"prompt": str(prompt), "context": None if context is None else str(context)})


def llm_query_batched(prompts):
    items = []
    for p in prompts:
        if isinstance(p, (tuple, list)) and len(p) == 2:
            items.append({"prompt": str(p[0]), "context": str(p[1])})
        else:
            items.append({"prompt": str(p), "context": None})
    return _rpc("llm_batch", {"items": items})


def rlm_query(instruction, context=None):
    return _rpc("rlm", {"instruction": str(instruction),
                        "context": None if context is None else str(context)})


ALLOWED_IMPORTS = {
    "json", "re", "math", "statistics", "collections", "itertools", "datetime",
    "csv", "io", "textwrap", "decimal", "fractions", "unicodedata", "string",
    "hashlib", "bisect", "heapq", "operator", "functools", "typing",
}


def _safe_import(name, globals=None, locals=None, fromlist=(), level=0):
    root = name.split(".")[0]
    if level != 0 or root not in ALLOWED_IMPORTS:
        raise ImportError(f"import not allowed: {name}")
    return __import__(name, globals, locals, fromlist, level)


SAFE_BUILTINS = {
    "__import__": _safe_import,
    "print": print, "len": len, "range": range, "sorted": sorted, "sum": sum,
    "min": min, "max": max, "enumerate": enumerate, "zip": zip, "map": map,
    "filter": filter, "any": any, "all": all, "abs": abs, "round": round,
    "repr": repr, "str": str, "int": int, "float": float, "bool": bool,
    "list": list, "dict": dict, "set": set, "tuple": tuple, "frozenset": frozenset,
    "isinstance": isinstance, "issubclass": issubclass, "type": type,
    "Exception": Exception, "ValueError": ValueError, "KeyError": KeyError,
    "TypeError": TypeError, "IndexError": IndexError, "RuntimeError": RuntimeError,
    "StopIteration": StopIteration, "ZeroDivisionError": ZeroDivisionError,
    "ImportError": ImportError, "AttributeError": AttributeError,
    "True": True, "False": False, "None": None,
}


def main() -> None:
    os.makedirs(REQ_DIR, exist_ok=True)
    os.makedirs(RES_DIR, exist_ok=True)
    answer: dict = {"ready": False, "content": ""}
    ns = {"__name__": "__repl__", "__builtins__": SAFE_BUILTINS,
          "corpus": CorpusProxy(), "llm_query": llm_query,
          "llm_query_batched": llm_query_batched, "rlm_query": rlm_query,
          "answer": answer}
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            req = json.loads(line)
        except json.JSONDecodeError:
            print(json.dumps({"ok": False, "error": "bad protocol frame"}), flush=True)
            continue
        if req.get("op") == "shutdown":
            print(json.dumps({"ok": True}), flush=True)
            return
        code = req.get("code", "")
        out = io.StringIO()
        error = None
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(out):
                exec(compile(code, "<cell>", "exec"), ns, ns)
        except BaseException as exc:  # noqa: BLE001 - report, never crash the REPL
            error = f"{type(exc).__name__}: {exc}"
            tb = traceback.format_exc(limit=2)
        stdout = out.getvalue()
        if len(stdout) > MAX_OUT:
            stdout = stdout[:MAX_OUT] + "\n...[stdout truncated]"
        try:
            ans = json.loads(json.dumps(ns.get("answer", {}), default=str))
        except Exception:
            ans = {"ready": False, "content": str(ns.get("answer"))[:2000]}
        resp = {"ok": error is None, "stdout": stdout, "error": error, "answer": ans}
        print(json.dumps(resp), flush=True)


if __name__ == "__main__":
    main()
