"""Model client interface and token/cost accounting."""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any, Protocol


@dataclass
class LLMResponse:
    text: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0
    cost_usd: float = 0.0
    latency_ms: float = 0.0
    cached: bool = False
    meta: dict[str, Any] = field(default_factory=dict)

    def to_dict(self) -> dict[str, Any]:
        return {"text": self.text, "model": self.model, "input_tokens": self.input_tokens,
                "output_tokens": self.output_tokens, "cost_usd": round(self.cost_usd, 6),
                "latency_ms": round(self.latency_ms, 2), "cached": self.cached}


class LLMClient(Protocol):
    model: str

    def complete(self, system: str, user: str, temperature: float = 0.0,
                 max_tokens: int = 1024) -> LLMResponse: ...


def timed(fn):
    start = time.perf_counter()
    out = fn()
    out.latency_ms = (time.perf_counter() - start) * 1000
    return out
