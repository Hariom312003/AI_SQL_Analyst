"""Loads evals/config.yaml, with a few environment-variable overrides."""
from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

import yaml

EVALS_DIR = Path(__file__).resolve().parent
REPO_ROOT = EVALS_DIR.parent


@dataclass(frozen=True)
class GateThresholds:
    max_accuracy_drop_points: float = 3.0
    max_cost_increase_pct: float = 20.0
    max_p95_latency_increase_pct: float = 20.0
    min_latency_increase_s: float = 0.5


@dataclass(frozen=True)
class Settings:
    admin_url: str
    provider: str
    models: dict
    rpm: float
    max_retries: int
    case_timeout_s: float
    request_timeout_s: float
    max_usd: float
    gate: GateThresholds

    def model_for(self, provider: str) -> str:
        return os.getenv("EVAL_MODEL") or self.models[provider]


def load_settings(path: Path | None = None) -> Settings:
    raw = yaml.safe_load((path or EVALS_DIR / "config.yaml").read_text(encoding="utf-8"))
    llm, run = raw["llm"], raw["run"]
    return Settings(
        admin_url=os.getenv("EVAL_ADMIN_DATABASE_URL") or raw["database"]["admin_url"],
        provider=os.getenv("EVAL_PROVIDER") or llm["provider"],
        models=dict(llm["model"]),
        rpm=float(os.getenv("EVAL_RPM") or llm["rpm"]),
        max_retries=int(llm["max_retries"]),
        case_timeout_s=float(run["case_timeout_s"]),
        request_timeout_s=float(run["request_timeout_s"]),
        max_usd=float(os.getenv("EVAL_MAX_USD") or run["max_usd"]),
        gate=GateThresholds(**raw["gate"]),
    )
