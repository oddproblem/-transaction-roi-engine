"""Finds a person asking the same thing again in different words.

Messages become character 3-gram counts and are compared by cosine similarity, so
"where is my order" and "wheres my order??" count as the same question. It needs no
model call, costs nothing per transaction and gives the same answer every time.
"""
from __future__ import annotations
import re
from collections import Counter
from math import sqrt

STOP = set("a an the is are was i my me to of for in on it you your please can could do does hi hello ok just still so and".split())


def _grams(text: str) -> Counter:
    words = [w for w in re.findall(r"[a-z0-9]+", text.lower().replace("'", "")) if w not in STOP]
    s = " " + " ".join(words) + " "
    return Counter(s[i:i + 3] for i in range(len(s) - 2))


def similarity(a: str, b: str) -> float:
    x, y = _grams(a), _grams(b)
    dot = sum(n * y[g] for g, n in x.items())
    size = sqrt(sum(n * n for n in x.values()) * sum(n * n for n in y.values()))
    return dot / size if size else 0.0


def repeated(messages: list[str], threshold: float) -> tuple[int, int | None]:
    """Largest group of similar messages, and the position of its second member."""
    best: list[int] = []
    for i, anchor in enumerate(messages):
        group = [i] + [j for j in range(i + 1, len(messages)) if similarity(anchor, messages[j]) >= threshold]
        if len(group) > len(best):
            best = group
    return (len(best), best[1]) if len(best) > 1 else (len(best), None)
