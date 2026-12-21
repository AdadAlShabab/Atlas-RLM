"""Pick a model client per role (root / sub / hard) from config."""
from __future__ import annotations

from atlas.config import CONFIG, Config
from atlas.llm.base import LLMResponse
from atlas.llm.mock import MockLLM
from atlas.llm.openai_compat import OpenAICompatClient


class LLMRegistry:
    def __init__(self, config: Config = CONFIG, backend: str | None = None,
                 model_override: str | None = None):
        self.config = config
        self.backend = backend or config.model_backend
        self.model_override = model_override
        self._clients: dict[str, object] = {}

    def _make(self, model: str):
        if self.backend == "openai":
            return OpenAICompatClient(model, self.config.openai_base_url,
                                      self.config.openai_api_key, self.config.prices)
        return MockLLM(model)

    def client(self, role: str = "root"):
        if self.model_override and role == "root":
            model = self.model_override
        else:
            model = {"root": self.config.root_model, "sub": self.config.sub_model,
                     "hard": self.config.hard_model}.get(role, self.config.root_model)
        if model not in self._clients:
            self._clients[model] = self._make(model)
        return self._clients[model]

    def complete(self, role: str, system: str, user: str, max_tokens: int = 1024,
                 temperature: float = 0.0) -> LLMResponse:
        return self.client(role).complete(system, user, temperature=temperature,
                                          max_tokens=max_tokens)

    @property
    def is_mock(self) -> bool:
        return self.backend != "openai"


__all__ = ["LLMRegistry", "LLMResponse"]
