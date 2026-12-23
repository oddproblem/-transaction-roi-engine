"""Turns one transaction into one receipt: outcome, cost, value, penalty, ROI."""
from __future__ import annotations
from calendar import monthrange
from collections import defaultdict
from datetime import date, datetime
from typing import Any, Iterable
from pydantic import BaseModel, Field
from .config import Config, Money
from .loops import repeated
from .rules import explain, matches


class Event(BaseModel):
    """One step of work. `usage` maps a cost driver to how much of it was used."""
    step: str
    usage: dict[str, float] = {}
    error: bool = False
    retry: bool = False
    message: str | None = None  # what the customer said, if this step was a message


class Transaction(BaseModel):
    id: str
    industry: str
    type: str
    at: datetime
    journey: str
    channel: str
    team: str
    events: list[Event]
    signals: dict[str, Any] = Field(default_factory=dict)  # facts from business systems, may arrive late

    @property
    def day(self) -> date:
        return self.at.date()


def _money(m: Money, facts: dict[str, Any]) -> float:
    amount = m.fixed
    if m.rate:
        base = facts.get(m.of)
        if base is None:
            raise ValueError(f"money rule needs '{m.of}' but the transaction does not have it")
        amount += m.rate * float(base)
    return min(amount, m.cap) if m.cap is not None else amount


def _usage(tx: Transaction, driver: str) -> float:
    return sum(e.usage.get(driver, 0) for e in tx.events)


def daily_usage(txs: Iterable[Transaction], cfg: Config) -> dict[str, float]:
    """Total use of every pool driver across one industry's day, for splitting shared bills."""
    totals: dict[str, float] = defaultdict(float)
    drivers = {p.allocate_by for p in cfg.shared_pools.values()}
    for tx in txs:
        for d in drivers:
            totals[d] += _usage(tx, d)
    return totals


def evaluate(tx: Transaction, cfg: Config, day_totals: dict[str, float]) -> dict[str, Any]:
    kind = cfg.transaction_types.get(tx.type)
    if kind is None:
        raise ValueError(f"'{tx.type}' is not defined in {cfg.industry} v{cfg.version}")

    # 1. Facts: what the business systems reported, plus what the engine can see itself.
    spoken = [(i, e.message) for i, e in enumerate(tx.events) if e.message]
    repeats, second = repeated([m for _, m in spoken], cfg.loop.similarity)
    looped = repeats >= cfg.loop.min_repeats
    facts = {**tx.signals,
             "engine.looped": looped,
             "engine.repeats": repeats,
             "engine.errors": sum(e.error for e in tx.events),
             "engine.last_step_failed": bool(tx.events and tx.events[-1].error)}

    # 2. Outcome: first matching rule wins. Disagreeing rules or no rule means a person should look,
    #    unless the winning rule rests on firm evidence such as a reopened ticket.
    hits = [o for o in kind.outcomes if matches(o.when, facts)]
    outcome = hits[0] if hits else kind.otherwise
    if not hits:
        review = "No rule matched"
    elif len({o.cls for o in hits}) > 1 and not outcome.settles:
        review = "Rules disagree: " + ", ".join(o.label for o in hits)
    else:
        review = None

    # 3. Direct cost, and how much of it was wasted (failed steps, retries, everything after a loop starts).
    loop_from = spoken[second][0] if looped and second is not None else None
    lines, waste = [], 0.0
    direct: dict[str, float] = defaultdict(float)
    for i, e in enumerate(tx.events):
        for name, qty in e.usage.items():
            driver = cfg.cost_drivers.get(name)
            if driver is None:
                raise ValueError(f"no rate for '{name}' in {cfg.industry} v{cfg.version}")
            direct[name] += qty
            if e.error or e.retry or (loop_from is not None and i >= loop_from):
                waste += qty * driver.rate
    for name, qty in direct.items():
        d = cfg.cost_drivers[name]
        lines.append({"label": d.label, "kind": d.kind, "qty": qty, "unit": d.unit, "rate": d.rate,
                      "amount": qty * d.rate, "shared": False})

    # 4. Shared cost: this transaction's share of the day's slice of each monthly bill.
    for pool in cfg.shared_pools.values():
        total = day_totals.get(pool.allocate_by, 0)
        if total:
            share = _usage(tx, pool.allocate_by) / total
            per_day = pool.monthly / monthrange(tx.day.year, tx.day.month)[1]
            lines.append({"label": pool.label, "kind": pool.kind, "qty": share, "unit": "of the day's bill",
                          "rate": per_day, "amount": share * per_day, "shared": True})

    infra = sum(x["amount"] for x in lines if x["kind"] == "infra")
    labour = sum(x["amount"] for x in lines if x["kind"] == "labour")
    cost = infra + labour
    value, penalty = _money(outcome.value, facts), _money(outcome.penalty, facts)
    net = value - penalty - cost
    return {
        "id": tx.id, "industry": tx.industry, "type": tx.type, "type_label": kind.label,
        "at": tx.at.isoformat(), "day": tx.day.isoformat(),
        "journey": tx.journey, "channel": tx.channel, "team": tx.team,
        "config_version": cfg.version, "outcome": outcome.cls, "outcome_code": outcome.code,
        "outcome_label": outcome.label, "because": explain(outcome.when, facts) if hits else "no rule matched",
        "review": review, "infra": infra, "labour": labour, "cost": cost, "waste": waste,
        "value": value, "penalty": penalty, "net": net,
        "roi": net / cost if cost else None,  # no cost, no ratio: never report infinity
        "lines": lines,
    }


DIMENSIONS = ("industry", "journey", "channel", "team", "type_label", "outcome", "day", "week")


def rollup(receipts: Iterable[dict[str, Any]], by: str) -> list[dict[str, Any]]:
    """ROI of a group is total net over total cost. Averaging each row's ROI would let cheap rows dominate."""
    if by not in DIMENSIONS:
        raise ValueError(f"group by one of {DIMENSIONS}")
    groups: dict[str, dict[str, Any]] = {}
    for r in receipts:
        if by == "week":
            y, w, _ = date.fromisoformat(r["day"]).isocalendar()
            key = f"{y}-W{w:02d}"
        else:
            key = r[by]
        g = groups.setdefault(key, {"key": key, "count": 0, "bad": 0,
                                    **{k: 0.0 for k in ("infra", "labour", "cost", "waste", "value", "penalty", "net")}})
        g["count"] += 1
        g["bad"] += r["outcome"] != "success"
        for k in ("infra", "labour", "cost", "waste", "value", "penalty", "net"):
            g[k] += r[k]
    for g in groups.values():
        g["roi"] = g["net"] / g["cost"] if g["cost"] else None
    return sorted(groups.values(), key=lambda g: g["key"] if by in ("day", "week") else g["net"])
