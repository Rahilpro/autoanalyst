"""Central configuration. Everything is overridable via environment variables (AA_*)."""

from __future__ import annotations

import os
from dataclasses import dataclass, replace
from pathlib import Path

DEFAULT_MODELS = {
    "mock": "mock-analyst-1",
    "mock-noisy": "mock-noisy-1",
    "anthropic": "claude-sonnet-5-5",
    "openai": "gpt-5-mini",
    "gemini": "gemini-3.8-flash",
}


def load_dotenv(path: str | Path = ".env") -> None:
    """Minimal .env loader (no dependency). Existing environment variables always win."""
    f = Path(path)
    if not f.is_file():
        return
    for line in f.read_text().splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        val = val.split(" #")[0].strip().strip("\"'")
        if key.strip() and val:
            os.environ.setdefault(key.strip(), val)


@dataclass(frozen=True)
class Settings:
    provider: str = "mock"  # mock | mock-noisy | anthropic | openai | gemini
    model: str = ""
    data_dir: Path = Path("data_lake")
    cache_dir: Path = Path(".autoanalyst_cache")
    use_cache: bool = True
    sandbox_timeout_s: int = 20
    sandbox_memory_mb: int = 2048
    max_steps: int = 8
    max_step_repairs: int = 1
    max_narrative_repairs: int = 1
    review_threshold: float = 0.95  # verification score below this routes the run to a human
    max_cost_usd: float = 1.0  # hard stop: a single run may not spend more than this on LLM calls
    experiment_budget_path: Path | None = None
    experiment_budget_usd: float | None = None
    experiment_max_api_attempts: int | None = None
    experiment_input_token_floor: int = 20_000
    experiment_max_input_tokens: int | None = None
    billing_mode: str = "standard"  # standard | gemini_free | gemini_bounded_free
    gemini_free_tier_attestation: Path | None = None
    gemini_bounded_pilot_attestation: Path | None = None
    gemini_bounded_transient_retries: int = 0

    def __post_init__(self):
        if (isinstance(self.gemini_bounded_transient_retries, bool) or
                not isinstance(self.gemini_bounded_transient_retries, int) or
                self.gemini_bounded_transient_retries not in (0, 1)):
            raise ValueError("bounded Gemini transient retries must be 0 or 1")

    @property
    def db_path(self) -> Path:
        return self.data_dir / "autoanalyst.db"

    @property
    def resolved_model(self) -> str:
        provider = self.provider.split(":")[0]
        if provider.startswith("mock"):  # the offline mock never uses (or is priced like) a real model
            return DEFAULT_MODELS[provider]
        return self.model or DEFAULT_MODELS.get(provider, "")

    @classmethod
    def from_env(cls, **overrides) -> Settings:
        load_dotenv()
        env = os.environ
        base = cls(
            provider=env.get("AA_PROVIDER", "mock"),
            model=env.get("AA_MODEL", ""),
            data_dir=Path(env.get("AA_DATA_DIR", "data_lake")),
            cache_dir=Path(env.get("AA_CACHE_DIR", ".autoanalyst_cache")),
            use_cache=env.get("AA_USE_CACHE", "1") == "1",
            sandbox_timeout_s=int(env.get("AA_SANDBOX_TIMEOUT", "20")),
            sandbox_memory_mb=int(env.get("AA_SANDBOX_MEMORY_MB", "2048")),
            review_threshold=float(env.get("AA_REVIEW_THRESHOLD", "0.95")),
            max_cost_usd=float(env.get("AA_MAX_COST_USD", "1.0")),
        )
        return replace(base, **{k: v for k, v in overrides.items() if v is not None})
