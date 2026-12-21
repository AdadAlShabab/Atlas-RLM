"""Static policy check before any generated code reaches a sandbox.

This is defence in depth, not the security boundary. The boundary is the
container (no network, read-only root, limits) plus the Corpushandle, which
re-checks entitlements. Both the host and the runner enforce this policy.
"""
from __future__ import annotations

import ast

ALLOWED_IMPORTS = {
    "json", "re", "math", "statistics", "collections", "itertools", "datetime",
    "csv", "io", "textwrap", "decimal", "fractions", "unicodedata", "string",
    "hashlib", "bisect", "heapq", "operator", "functools", "typing",
}
BANNED_NAMES = {
    "eval", "exec", "compile", "open", "__import__", "input", "breakpoint",
    "globals", "locals", "vars", "dir", "getattr", "setattr", "delattr",
    "exit", "quit", "memoryview", "classmethod", "staticmethod",
}
MAX_CODE_CHARS = 20000
MAX_LINES = 400


class PolicyError(ValueError):
    pass


class PolicyChecker(ast.NodeVisitor):
    def __init__(self) -> None:
        self.problems: list[str] = []

    def visit_Import(self, node: ast.Import) -> None:
        for alias in node.names:
            root = alias.name.split(".")[0]
            if root not in ALLOWED_IMPORTS:
                self.problems.append(f"import not allowed: {alias.name}")
        self.generic_visit(node)

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        root = (node.module or "").split(".")[0]
        if node.level or root not in ALLOWED_IMPORTS:
            self.problems.append(f"import not allowed: {node.module}")
        self.generic_visit(node)

    def visit_Name(self, node: ast.Name) -> None:
        if node.id in BANNED_NAMES:
            self.problems.append(f"name not allowed: {node.id}")
        self.generic_visit(node)

    def visit_Attribute(self, node: ast.Attribute) -> None:
        if node.attr.startswith("__"):
            self.problems.append(f"dunder attribute not allowed: {node.attr}")
        self.generic_visit(node)

    def visit_Global(self, node: ast.Global) -> None:
        self.generic_visit(node)


def check_code(code: str) -> None:
    if len(code) > MAX_CODE_CHARS:
        raise PolicyError(f"code too long ({len(code)} chars)")
    if code.count("\n") > MAX_LINES:
        raise PolicyError(f"too many lines ({code.count(chr(10))})")
    try:
        tree = ast.parse(code)
    except SyntaxError as exc:
        raise PolicyError(f"syntax error: {exc}") from exc
    checker = PolicyChecker()
    checker.visit(tree)
    if checker.problems:
        raise PolicyError("; ".join(checker.problems[:8]))
