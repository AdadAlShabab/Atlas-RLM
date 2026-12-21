"""OpenAI-compatible chat client (vLLM, LiteLLM, cloud gateways)."""
from __future__ import annotations

import time

import httpx

from atlas.config import ModelPrices
from atlas.llm.base import LLMResponse
from atlas.util import estimate_tokens


class OpenAICompatClient:
    def __init__(self, model: str, base_url: str, api_key: str,
                 prices: ModelPrices | None = None, timeout: float = 120.0):
        self.model = model
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.prices = prices or ModelPrices()
        self.timeout = timeout

    def complete(self, system: str, user: str, temperature: float = 0.0,
                 max_tokens: int = 1024) -> LLMResponse:
        start = time.perf_counter()
        payload = {
            "model": self.model,
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": user}],
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        last_error = ""
        for attempt in range(3):
            try:
                with httpx.Client(timeout=self.timeout) as client:
                    r = client.post(f"{self.base_url}/chat/completions", json=payload, headers=headers)
                if r.status_code == 429 or r.status_code >= 500:
                    last_error = f"HTTP {r.status_code}: {r.text[:300]}"
                    time.sleep(1.5 * (attempt + 1))
                    continue
                r.raise_for_status()
                data = r.json()
                text = data["choices"][0]["message"].get("content") or ""
                usage = data.get("usage", {})
                tin = int(usage.get("prompt_tokens") or estimate_tokens(system + user))
                tout = int(usage.get("completion_tokens") or estimate_tokens(text))
                cost = (tin * self.prices.input_per_mtok + tout * self.prices.output_per_mtok) / 1_000_000
                return LLMResponse(text=text, model=self.model, input_tokens=tin,
                                   output_tokens=tout, cost_usd=cost,
                                   latency_ms=(time.perf_counter() - start) * 1000,
                                   meta={"attempt": attempt + 1})
            except Exception as exc:  # network errors are retried
                last_error = str(exc)
                time.sleep(1.5 * (attempt + 1))
        raise RuntimeError(f"model call failed after retries: {last_error}")
