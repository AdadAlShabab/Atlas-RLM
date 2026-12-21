"""Hard budgets. Every model call and REPL iteration checks them first."""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


class BudgetExceeded(RuntimeError):
    def __init__(self, limit: str, detail: str):
        super().__init__(f"{limit}: {detail}")
        self.limit = limit
        self.detail = detail


@dataclass
class Budget:
    max_iterations: int = 12
    max_sub_calls: int = 60
    max_tokens: int = 400_000
    max_usd: float = 2.0
    wall_clock_s: float = 300.0

    iterations: int = 0
    sub_calls: int = 0
    tokens: int = 0
    cost_usd: float = 0.0
    started: float = field(default_factory=time.time)
    stopped_reason: str = ""
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    def check(self) -> None:
        with self._lock:
            elapsed = time.time() - self.started
            if self.iterations >= self.max_iterations:
                raise BudgetExceeded("max_iterations", f"{self.iterations}/{self.max_iterations}")
            if self.sub_calls >= self.max_sub_calls:
                raise BudgetExceeded("max_sub_calls", f"{self.sub_calls}/{self.max_sub_calls}")
            if self.tokens >= self.max_tokens:
                raise BudgetExceeded("max_tokens", f"{self.tokens}/{self.max_tokens}")
            if self.cost_usd >= self.max_usd:
                raise BudgetExceeded("max_usd", f"${self.cost_usd:.4f}/${self.max_usd:.2f}")
            if elapsed >= self.wall_clock_s:
                raise BudgetExceeded("wall_clock", f"{elapsed:.1f}s/{self.wall_clock_s:.0f}s")

    def begin_iteration(self) -> None:
        self.check()
        with self._lock:
            self.iterations += 1

    def add_sub_call(self, input_tokens: int = 0, output_tokens: int = 0, cost: float = 0.0) -> None:
        with self._lock:
            self.sub_calls += 1
            self.tokens += input_tokens + output_tokens
            self.cost_usd += cost

    def add_tokens(self, input_tokens: int, output_tokens: int, cost: float) -> None:
        with self._lock:
            self.tokens += input_tokens + output_tokens
            self.cost_usd += cost

    def elapsed(self) -> float:
        return time.time() - self.started

    def snapshot(self) -> dict[str, Any]:
        return {
            "max_iterations": self.max_iterations, "iterations": self.iterations,
            "max_sub_calls": self.max_sub_calls, "sub_calls": self.sub_calls,
            "max_tokens": self.max_tokens, "tokens": self.tokens,
            "max_usd": round(self.max_usd, 4), "cost_usd": round(self.cost_usd, 6),
            "wall_clock_s": self.wall_clock_s, "elapsed_s": round(self.elapsed(), 2),
            "stopped_reason": self.stopped_reason,
        }
