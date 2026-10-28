import os
import types
from dataclasses import replace

import pytest
from fastapi.testclient import TestClient

from autoanalyst.api import create_app
from autoanalyst.cli import main
from autoanalyst.config import Settings, load_dotenv
from autoanalyst.llm import (
    BaseLLM,
    BudgetExceededError,
    ConfigError,
    GeminiLLM,
    LLMResponse,
    OpenAILLM,
    make_llm,
)


def fake_openai(monkeypatch, seen):
    class Completions:
        def create(self, **kw):
            seen.update(kw)
            msg = types.SimpleNamespace(content='{"a": 1}')
            return types.SimpleNamespace(choices=[types.SimpleNamespace(message=msg, finish_reason="stop")],
                                         usage=types.SimpleNamespace(prompt_tokens=11, completion_tokens=22))

    def make_client(**kw):
        seen["client_kwargs"] = kw
        return types.SimpleNamespace(chat=types.SimpleNamespace(completions=Completions()))

    monkeypatch.setattr("openai.OpenAI", make_client)


def test_openai_reasoning_model_omits_temperature_and_adds_headroom(tmp_path, monkeypatch):
    seen = {}
    fake_openai(monkeypatch, seen)
    llm = OpenAILLM("gpt-5-mini", Settings(cache_dir=tmp_path, use_cache=False))
    r = llm.complete("S", "U", stage="t", max_tokens=1000)
    assert "temperature" not in seen and seen["reasoning_effort"] == "low" and seen["max_completion_tokens"] == 3000
    assert seen["client_kwargs"]["max_retries"] == 0
    assert (r.input_tokens, r.output_tokens) == (11, 22) and r.cost_usd > 0


def test_openai_classic_model_keeps_temperature(tmp_path, monkeypatch):
    seen = {}
    fake_openai(monkeypatch, seen)
    OpenAILLM("gpt-4o-mini", Settings(cache_dir=tmp_path, use_cache=False)).complete("S", "U", max_tokens=500)
    assert seen["temperature"] == 0.0 and "reasoning_effort" not in seen


def test_gemini_adapter_counts_thinking_tokens_and_sets_json_mode(tmp_path, monkeypatch):
    seen = {}

    class Models:
        def generate_content(self, **kw):
            seen.update(kw)
            um = types.SimpleNamespace(prompt_token_count=10, candidates_token_count=5, thoughts_token_count=20)
            return types.SimpleNamespace(text='{"a": 1}', usage_metadata=um)

    def make_client(**kw):
        seen["client_kwargs"] = kw
        return types.SimpleNamespace(models=Models())

    monkeypatch.setattr("google.genai.Client", make_client)
    llm = GeminiLLM("gemini-3.8-flash", Settings(cache_dir=tmp_path, use_cache=False))
    r = llm.complete("SYS", "USER", stage="t", max_tokens=100)
    cfg = seen["config"]
    assert seen["model"] == "gemini-3.8-flash" and seen["contents"] == "USER"
    assert cfg.system_instruction == "SYS" and cfg.response_mime_type == "application/json"
    assert cfg.max_output_tokens == 300
    assert cfg.automatic_continuation is False
    assert seen["client_kwargs"]["http_options"].retry_options.attempts == 1
    assert (r.input_tokens, r.output_tokens) == (10, 25)  # thinking tokens are billed as output


def test_gemini_36_adapter_omits_deprecated_temperature_parameter(tmp_path, monkeypatch):
    seen = {}

    class Models:
        def generate_content(self, **kwargs):
            seen.update(kwargs)
            usage = types.SimpleNamespace(prompt_token_count=8, candidates_token_count=12,
                                          thoughts_token_count=0)
            return types.SimpleNamespace(text='{"ok": true}', usage_metadata=usage)

    monkeypatch.setattr("google.genai.Client", lambda **_kwargs: types.SimpleNamespace(models=Models()))
    llm = GeminiLLM("gemini-3.6-flash", Settings(cache_dir=tmp_path, use_cache=False))
    result = llm.complete("system", "user", max_tokens=16)
    config = seen["config"].model_dump(exclude_none=True)
    assert seen["model"] == "gemini-3.6-flash"
    assert "temperature" not in config
    assert config["automatic_continuation"] is False
    assert result.input_tokens == 8 and result.output_tokens == 12


def test_missing_key_gives_actionable_error(monkeypatch):
    for k in ("GEMINI_API_KEY", "GOOGLE_API_KEY", "OPENAI_API_KEY", "ANTHROPIC_API_KEY"):
        monkeypatch.delenv(k, raising=False)
    with pytest.raises(ConfigError, match="GEMINI_API_KEY"):
        make_llm(Settings(provider="gemini"))
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    assert isinstance(make_llm(Settings(provider="gemini")), GeminiLLM)
    with pytest.raises(ConfigError, match="Unknown provider"):
        make_llm(Settings(provider="nope"))


def test_spend_cap_stops_runaway_costs(tmp_path):
    class Pricey(BaseLLM):
        name = "pricey"

        def _call(self, system, user, max_tokens, temperature):
            return LLMResponse("{}", 100_000, 50_000)

    llm = Pricey("claude-sonnet-5-5", Settings(cache_dir=tmp_path, use_cache=False, max_cost_usd=0.5))
    llm.complete("s", "u")  # costs about $1.05, over the cap
    with pytest.raises(BudgetExceededError):
        llm.complete("s", "u2")


def test_dotenv_loader_handles_comments_quotes_and_existing_env(tmp_path, monkeypatch):
    f = tmp_path / ".env"
    f.write_text('# comment\nAA_T1=plain   # trailing note\nAA_T2="quoted value"\nAA_T3=fromfile\nEMPTY=\n')
    monkeypatch.setenv("AA_T3", "already-set")
    for k in ("AA_T1", "AA_T2", "EMPTY"):
        monkeypatch.delenv(k, raising=False)
    try:
        load_dotenv(f)
        assert os.environ["AA_T1"] == "plain" and os.environ["AA_T2"] == "quoted value"
        assert os.environ["AA_T3"] == "already-set" and "EMPTY" not in os.environ
    finally:
        for k in ("AA_T1", "AA_T2"):
            os.environ.pop(k, None)


def test_cli_check_and_missing_key_exit_codes(capsys, monkeypatch, tmp_path):
    assert main(["check", "--provider", "mock", "--data-dir", str(tmp_path)]) == 0
    assert '"ok": true' in capsys.readouterr().out
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)
    assert main(["check", "--provider", "openai", "--data-dir", str(tmp_path)]) == 1
    assert "OPENAI_API_KEY" in capsys.readouterr().err


def test_api_reports_missing_key_as_503(settings, sales_csv, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.delenv("GOOGLE_API_KEY", raising=False)
    client = TestClient(create_app(replace(settings, provider="gemini")))
    with open(sales_csv, "rb") as fh:
        r = client.post("/analyze", files={"file": ("s.csv", fh, "text/csv")})
    assert r.status_code == 503 and "GEMINI_API_KEY" in r.json()["detail"]

def test_mock_provider_ignores_aa_model_and_is_free(sales_csv, settings):
    from autoanalyst.pipeline import run_pipeline

    s = replace(settings, provider="mock", model="gemini-3.6-flash")

    assert s.resolved_model == "mock-analyst-1"

    run = run_pipeline(sales_csv, s)

    assert run["model"] == "mock-analyst-1"
    assert run["usage"]["cost_usd"] == 0
