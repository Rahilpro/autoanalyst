import json
import re
from pathlib import Path

import numpy as np
import pandas as pd
import pytest

from autoanalyst.config import Settings
from autoanalyst.llm import BaseLLM, LLMResponse


@pytest.fixture
def settings(tmp_path):
    return Settings(provider="mock", data_dir=tmp_path / "lake", cache_dir=tmp_path / "cache", use_cache=False,
                    sandbox_timeout_s=15)


@pytest.fixture
def sales_csv(tmp_path) -> Path:
    rng = np.random.default_rng(1)
    n = 400
    df = pd.DataFrame({
        "Order ID": np.arange(n),
        "Order Date": (pd.Timestamp("2024-01-01") + pd.to_timedelta(rng.integers(0, 300, n), unit="D")).strftime("%Y-%m-%d"),
        "Region": rng.choice(["North", "South", "West"], n),
        "Revenue ($)": np.round(rng.gamma(3, 50, n), 2),
        "Units": rng.integers(1, 9, n),
        "Customer Email": [f"user{i}@secret-corp.com" for i in range(n)],
    })
    df["Units"] = (df["Revenue ($)"] / 40 + rng.normal(0, 1, n)).round().clip(1, None)
    p = tmp_path / "sales.csv"
    df.to_csv(p, index=False)
    return p


class ScriptedLLM(BaseLLM):
    """Returns canned replies keyed by <task> tag and records every prompt it receives."""

    name = "scripted"

    def __init__(self, replies: dict, settings=None):
        super().__init__("scripted-1", settings, use_cache=False)
        self.replies = replies
        self.prompts: list[str] = []

    def _call(self, system, user, max_tokens, temperature):
        self.prompts.append(user)
        task = re.search(r"<task>(\w+)</task>", user).group(1)
        reply = self.replies[task]
        reply = reply(user) if callable(reply) else reply
        text = reply if isinstance(reply, str) else json.dumps(reply)
        return LLMResponse(text, 10, 10)
