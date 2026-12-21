"""Runtime configuration. Values come from environment variables only."""
from __future__ import annotations

import os
from dataclasses import dataclass, field, replace
from pathlib import Path


def _env_bool(name: str, default: bool = False) -> bool:
    return os.getenv(name, "1" if default else "0").lower() in {"1", "true", "yes", "on"}


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.getenv(name, str(default)))
    except ValueError:
        return default


@dataclass(frozen=True)
class ModelPrices:
    """USD per 1M tokens. Replace with your contracted prices."""

    input_per_mtok: float = 1.00
    output_per_mtok: float = 4.00


@dataclass(frozen=True)
class Config:
    db_path: str = "./data/atlas.db"
    runs_dir: str = "./data/runs"
    web_dir: str = str(Path(__file__).parent / "api" / "static")

    model_backend: str = "mock"  # mock | openai
    openai_base_url: str = "http://127.0.0.1:8000/v1"
    openai_api_key: str = ""
    root_model: str = "mock-root"
    sub_model: str = "mock-sub"
    hard_model: str = "mock-root"

    sandbox_backend: str = "subprocess"  # subprocess | docker
    sandbox_image: str = "atlas-rlm/sandbox:0.1.0"
    # Host path that matches runs_dir when the API runs in a container and the
    # Docker daemon is on the host. Needed for Docker-outside-of-Docker binds.
    sandbox_host_runs_dir: str | None = None
    sandbox_timeout_s: int = 20
    max_output_chars: int = 12000

    default_budget_usd: float = 2.0
    hard_budget_usd: float = 10.0
    max_iterations: int = 12
    max_sub_calls: int = 60
    max_depth: int = 1
    wall_clock_s: int = 300

    concurrency: int = 4
    cache_enabled: bool = True
    otel_enabled: bool = False

    prices: ModelPrices = field(default_factory=ModelPrices)

    @classmethod
    def from_env(cls) -> "Config":
        base = cls()
        return replace(
            base,
            db_path=os.getenv("ATLAS_DB_PATH", base.db_path),
            runs_dir=os.getenv("ATLAS_RUNS_DIR", base.runs_dir),
            model_backend=os.getenv("ATLAS_MODEL_BACKEND", base.model_backend),
            openai_base_url=os.getenv("ATLAS_OPENAI_BASE_URL", base.openai_base_url),
            openai_api_key=os.getenv("ATLAS_OPENAI_API_KEY", ""),
            root_model=os.getenv("ATLAS_ROOT_MODEL", base.root_model),
            sub_model=os.getenv("ATLAS_SUB_MODEL", base.sub_model),
            hard_model=os.getenv("ATLAS_HARD_MODEL", base.root_model),
            sandbox_backend=os.getenv("ATLAS_SANDBOX_BACKEND", base.sandbox_backend),
            sandbox_image=os.getenv("ATLAS_SANDBOX_IMAGE", base.sandbox_image),
            sandbox_host_runs_dir=os.getenv("ATLAS_SANDBOX_HOST_RUNS_DIR") or None,
            sandbox_timeout_s=_env_int("ATLAS_SANDBOX_TIMEOUT", base.sandbox_timeout_s),
            max_output_chars=_env_int("ATLAS_MAX_OUTPUT_CHARS", base.max_output_chars),
            default_budget_usd=_env_float("ATLAS_DEFAULT_BUDGET_USD", base.default_budget_usd),
            hard_budget_usd=_env_float("ATLAS_HARD_BUDGET_USD", base.hard_budget_usd),
            max_iterations=_env_int("ATLAS_MAX_ITERATIONS", base.max_iterations),
            max_sub_calls=_env_int("ATLAS_MAX_SUB_CALLS", base.max_sub_calls),
            max_depth=_env_int("ATLAS_MAX_DEPTH", base.max_depth),
            wall_clock_s=_env_int("ATLAS_WALL_CLOCK_SECONDS", base.wall_clock_s),
            concurrency=_env_int("ATLAS_CONCURRENCY", base.concurrency),
            cache_enabled=_env_bool("ATLAS_CACHE", base.cache_enabled),
            otel_enabled=_env_bool("ATLAS_OTEL_ENABLED", base.otel_enabled),
        )

    def ensure_dirs(self) -> None:
        Path(self.db_path).parent.mkdir(parents=True, exist_ok=True)
        Path(self.runs_dir).mkdir(parents=True, exist_ok=True)


CONFIG = Config.from_env()
