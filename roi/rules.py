"""Conditions written in config. Plain data, never executed as code."""
from __future__ import annotations
from typing import Any

OPS = {
    "is": lambda a, b: a == b,
    "gte": lambda a, b: a is not None and a >= b,
    "lte": lambda a, b: a is not None and a <= b,
    "in": lambda a, b: a in b,
}


def matches(cond: dict[str, Any], facts: dict[str, Any]) -> bool:
    if "all" in cond:
        return all(matches(c, facts) for c in cond["all"])
    if "any" in cond:
        return any(matches(c, facts) for c in cond["any"])
    if "not" in cond:
        return not matches(cond["not"], facts)
    tests = [k for k in cond if k != "signal"]
    if "signal" not in cond or not tests or any(t not in OPS for t in tests):
        raise ValueError(f"bad condition: {cond}")
    return all(OPS[t](facts.get(cond["signal"]), cond[t]) for t in tests)


def explain(cond: dict[str, Any], facts: dict[str, Any]) -> str:
    """The part of the rule that was true, in words, for the receipt."""
    if "all" in cond:
        return " and ".join(explain(c, facts) for c in cond["all"])
    if "any" in cond:
        return " or ".join(explain(c, facts) for c in cond["any"] if matches(c, facts))
    if "not" in cond:
        return f"not ({explain(cond['not'], facts)})"
    return f"{cond['signal']} = {facts.get(cond['signal'])}"
