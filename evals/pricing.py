"""Token prices, read from the dated prices.yaml."""
from __future__ import annotations

from datetime import date
from pathlib import Path

import yaml

from evals.settings import EVALS_DIR


class PriceTable:
    def __init__(self, data: dict, today: date | None = None):
        self.checked_on = data.get("checked_on")
        self.sources = data.get("sources", {})
        self._models = data["models"]
        self._today = (today or date.today()).isoformat()

    @classmethod
    def load(cls, path: Path | None = None, today: date | None = None) -> "PriceTable":
        text = (path or EVALS_DIR / "prices.yaml").read_text(encoding="utf-8")
        return cls(yaml.safe_load(text), today)

    def _match(self, model: str | None) -> str | None:
        """Longest priced name that the model id starts with, so that a served
        id like 'x-flash-001' matches 'x-flash' but 'x-flash-lite' does not."""
        if not model:
            return None
        for name in sorted(self._models, key=len, reverse=True):
            if model == name or (model.startswith(name + "-") and model[len(name) + 1 :][:1].isdigit()):
                return name
        return None

    def rate(self, requested: str, served: str | None = None) -> tuple[float, float] | None:
        name = self._match(served) or self._match(requested)
        if name is None:
            return None
        current = [p for p in self._models[name] if p["from"] <= self._today]
        entry = max(current, key=lambda p: p["from"])
        return float(entry["input"]), float(entry["output"])

    def cost(self, requested: str, served: str | None, input_tokens: int, output_tokens: int) -> float:
        rate = self.rate(requested, served)
        if rate is None:
            return 0.0
        return (input_tokens * rate[0] + output_tokens * rate[1]) / 1_000_000
