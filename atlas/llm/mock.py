"""Deterministic offline stand-in for a language model.

This is NOT a model. It is a phrase extractor with fixed rules. Every result
produced with it is labelled `backend: mock`, and the demo report states that
model-quality numbers are not measured in this mode.
"""
from __future__ import annotations

import re

from atlas.llm.base import LLMResponse
from atlas.util import estimate_tokens

_NUM = re.compile(r"-?\d+(?:\.\d+)?")
_DATE = re.compile(r"\b\d{4}-\d{2}-\d{2}\b")
_AMOUNT = re.compile(r"(?:\$|USD\s*)\d[\d,]*(?:\.\d+)?")


class MockLLM:
    """Rule-based extractor. Deterministic for a given prompt and context."""

    def __init__(self, model: str = "mock"):
        self.model = model

    def complete(self, system: str, user: str, temperature: float = 0.0,
                 max_tokens: int = 1024) -> LLMResponse:
        text = self._answer(system, user)
        tin = estimate_tokens(system + user)
        tout = estimate_tokens(text)
        return LLMResponse(text=text, model=self.model, input_tokens=tin, output_tokens=tout,
                           cost_usd=0.0, latency_ms=0.0, meta={"backend": "mock"})

    def _answer(self, system: str, user: str) -> str:
        low = (system + " " + user).lower()
        # Extraction requests from the reference policy include "Return only".
        if "return only" in low:
            if "count" in low or "integer" in low:
                nums = _NUM.findall(user)
                return nums[0] if nums else "0"
            if "day" in low or "notice" in low:
                m = re.search(r"(\d+)\s+days", user, re.I)
                return m.group(1) if m else "0"
            if "date" in low:
                m = _DATE.search(user)
                return m.group(0) if m else "unknown"
            if "amount" in low or "cap" in low or "usd" in low:
                m = _AMOUNT.search(user)
                return m.group(0) if m else "unknown"
        if "yes or no" in low:
            return "yes" if re.search(r"\b(yes|true|shall|must|required)\b", user, re.I) else "no"
        # Default: quote a short sentence, explicitly framed as unverified.
        context = user.split("CONTEXT:", 1)[-1] if "CONTEXT:" in user else user
        sentences = re.split(r"(?<=[.!?])\s+", context.strip())
        for s in sentences:
            if len(s) > 20:
                return s.strip()[:400]
        return "MOCK: no extractable content."
