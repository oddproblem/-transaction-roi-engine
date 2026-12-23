"""Loads and validates versioned configuration.

A config file describes one industry for one period: what work costs, what each
transaction type can end in, and what each ending is worth. A transaction is always
priced with the version that was in force on the day it happened.
"""
from __future__ import annotations
from datetime import date
from pathlib import Path
from typing import Any, Literal
import yaml
from pydantic import BaseModel, ConfigDict, Field, model_validator

OutcomeClass = Literal["success", "wrong", "looped", "errored", "no_answer"]


class Strict(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Driver(Strict):
    label: str
    kind: Literal["infra", "labour"]
    unit: str
    rate: float = Field(ge=0)


class Pool(Strict):
    """A shared monthly bill, split across the day's transactions by use of one driver."""
    label: str
    kind: Literal["infra", "labour"]
    monthly: float = Field(ge=0)
    allocate_by: str


class Money(Strict):
    """fixed + rate * <a number on the transaction>, optionally capped."""
    fixed: float = 0
    rate: float = 0
    of: str | None = None
    cap: float | None = None

    @model_validator(mode="after")
    def _needs_source(self):
        if self.rate and not self.of:
            raise ValueError("a money rule with 'rate' also needs 'of'")
        return self


class Outcome(Strict):
    code: str
    label: str
    cls: OutcomeClass = Field(alias="class")
    when: dict[str, Any] = {}
    value: Money = Money()
    penalty: Money = Money()
    settles: bool = False  # firm evidence: do not ask a person even if another rule also matched


class TxType(Strict):
    label: str
    outcomes: list[Outcome]
    otherwise: Outcome  # used when no rule matches; always goes to review


class LoopRule(Strict):
    min_repeats: int = Field(3, ge=2)
    similarity: float = Field(0.55, gt=0, le=1)


class Config(Strict):
    industry: str
    label: str
    version: int
    effective_from: date
    currency: str = "USD"
    note: str = ""
    cost_drivers: dict[str, Driver]
    shared_pools: dict[str, Pool] = {}
    loop: LoopRule = LoopRule()
    transaction_types: dict[str, TxType]

    @model_validator(mode="after")
    def _references_exist(self):
        for name, pool in self.shared_pools.items():
            if pool.allocate_by not in self.cost_drivers:
                raise ValueError(f"pool '{name}' allocates by unknown driver '{pool.allocate_by}'")
        for name, t in self.transaction_types.items():
            codes = [o.code for o in t.outcomes] + [t.otherwise.code]
            if len(codes) != len(set(codes)):
                raise ValueError(f"'{name}' repeats an outcome code")
        return self


def parse(text: str) -> Config:
    return Config.model_validate(yaml.safe_load(text))


class Registry:
    def __init__(self, folder: str | Path):
        self.by_industry: dict[str, list[Config]] = {}
        self.source: dict[tuple[str, int], str] = {}
        for path in sorted(Path(folder).glob("*/*.yaml")):
            self.add(path.read_text(encoding="utf-8"))

    def add(self, text: str) -> Config:
        cfg = parse(text)
        versions = self.by_industry.setdefault(cfg.industry, [])
        if any(v.version == cfg.version for v in versions):
            raise ValueError(f"{cfg.industry} v{cfg.version} already exists; versions are never edited in place")
        if any(v.effective_from == cfg.effective_from for v in versions):
            raise ValueError(f"{cfg.industry} already has a version starting {cfg.effective_from}")
        versions.append(cfg)
        versions.sort(key=lambda v: v.effective_from)
        self.source[(cfg.industry, cfg.version)] = text
        return cfg

    def in_force(self, industry: str, day: date) -> Config:
        live = [v for v in self.by_industry.get(industry, []) if v.effective_from <= day]
        if not live:
            raise LookupError(f"no configuration for '{industry}' on {day}")
        return live[-1]
