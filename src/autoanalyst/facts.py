"""The fact ledger: every number the report may cite originates here.

Facts come from two trusted sources only: the deterministic profiler and sandboxed
analysis code. The LLM never creates facts; it can only reference them.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass
from typing import Any


@dataclass
class Fact:
    id: str
    source: str  # "profile" or a step id such as "S1"
    description: str
    value: Any  # float | int | str | None
    # Optional structural labels, recorded by the result registrar, never inferred from prose.
    metric: str | None = None
    entity: str | None = None

    @property
    def is_numeric(self) -> bool:
        return (
            isinstance(self.value, (int, float))
            and not isinstance(self.value, bool)
            and math.isfinite(float(self.value))
        )


class FactLedger:
    def __init__(self) -> None:
        self._facts: list[Fact] = []
        self._by_id: dict[str, Fact] = {}

    def add(self, source: str, description: str, value: Any, *,
            metric: str | None = None, entity: str | None = None) -> str:
        fid = f"F{len(self._facts) + 1:03d}"
        fact = Fact(fid, source, description, value, metric, entity)
        self._facts.append(fact)
        self._by_id[fid] = fact
        return fid

    def __len__(self) -> int:
        return len(self._facts)

    def __iter__(self):
        return iter(self._facts)

    def get(self, fid: str) -> Fact | None:
        return self._by_id.get(fid)

    def numeric(self) -> list[Fact]:
        return [f for f in self._facts if f.is_numeric]

    def to_prompt(self) -> str:
        """Compact, line-oriented form shown to the LLM: `F012 [S1] description: value`."""
        return "\n".join(f"{f.id} [{f.source}] {f.description}: {format_value(f.value)}" for f in self._facts)

    def to_list(self) -> list[dict]:
        return [asdict(f) for f in self._facts]

    @classmethod
    def from_list(cls, rows: list[dict]) -> FactLedger:
        ledger = cls()
        for r in rows:
            ledger._facts.append(Fact(**r))
            ledger._by_id[r["id"]] = ledger._facts[-1]
        return ledger


def format_value(v: Any) -> str:
    if v is None:
        return "n/a"
    if isinstance(v, bool):
        return str(v)
    if isinstance(v, int):
        return f"{v:,}"
    if isinstance(v, float):
        return f"{v:,.4f}".rstrip("0").rstrip(".") if abs(v) < 1e15 else f"{v:.4g}"
    return str(v)
