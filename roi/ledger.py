"""Stores transactions and receipts. A receipt is never overwritten: a change adds a new revision."""
from __future__ import annotations
import json
import sqlite3
from collections import defaultdict
from datetime import date
from typing import Any
from .config import Config, Registry
from .engine import Transaction, daily_usage, evaluate

SCHEMA = """
create table if not exists tx(id text primary key, industry text, day text, body text);
create index if not exists tx_day on tx(industry, day);
create table if not exists receipt(id text, revision integer, reason text, body text, primary key(id, revision));
"""


class Ledger:
    def __init__(self, registry: Registry, path: str = ":memory:"):
        self.registry = registry
        self.db = sqlite3.connect(path, check_same_thread=False)
        self.db.executescript(SCHEMA)

    def _day(self, industry: str, day: str) -> list[Transaction]:
        rows = self.db.execute("select body from tx where industry=? and day=?", (industry, day))
        return [Transaction.model_validate_json(b) for (b,) in rows]

    def _reprice(self, industry: str, day: str, reasons: dict[str, str]) -> None:
        """Shared bills are split by the day, so one change can move every receipt of that day."""
        cfg, txs = self.registry.in_force(industry, date.fromisoformat(day)), self._day(industry, day)
        totals = daily_usage(txs, cfg)
        for tx in txs:
            new = evaluate(tx, cfg, totals)
            old = self.db.execute("select revision, body from receipt where id=? order by revision desc limit 1", (tx.id,)).fetchone()
            body = json.dumps(new)
            if old and old[1] == body:
                continue
            reason = reasons.get(tx.id, "Shared cost re-split")
            self.db.execute("insert into receipt values(?,?,?,?)", (tx.id, (old[0] + 1) if old else 1, reason, body))

    def add(self, txs: list[Transaction]) -> int:
        """Safe to send twice: a transaction id that is already stored is skipped."""
        days: dict[tuple[str, str], dict[str, str]] = defaultdict(dict)
        with self.db:
            for tx in txs:
                cfg = self.registry.in_force(tx.industry, tx.day)
                evaluate(tx, cfg, {})  # reject bad data before storing anything
                cur = self.db.execute("insert or ignore into tx values(?,?,?,?)",
                                      (tx.id, tx.industry, tx.day.isoformat(), tx.model_dump_json()))
                if cur.rowcount:
                    days[(tx.industry, tx.day.isoformat())][tx.id] = "First priced"
            for (industry, day), reasons in days.items():
                self._reprice(industry, day, reasons)
        return sum(len(r) for r in days.values())

    def signal(self, tx_id: str, signals: dict[str, Any]) -> dict[str, Any]:
        """A fact that arrived later, such as a reopened ticket. May turn a success into a wrong outcome."""
        row = self.db.execute("select body from tx where id=?", (tx_id,)).fetchone()
        if not row:
            raise LookupError(tx_id)
        tx = Transaction.model_validate_json(row[0])
        tx.signals.update(signals)
        with self.db:
            self.db.execute("update tx set body=? where id=?", (tx.model_dump_json(), tx_id))
            self._reprice(tx.industry, tx.day.isoformat(), {tx_id: "Late signal: " + ", ".join(signals)})
        return self.history(tx_id)[-1]

    def history(self, tx_id: str) -> list[dict[str, Any]]:
        rows = self.db.execute("select revision, reason, body from receipt where id=? order by revision", (tx_id,)).fetchall()
        if not rows:
            raise LookupError(tx_id)
        return [{"revision": n, "reason": why, **json.loads(b)} for n, why, b in rows]

    def receipts(self, industry: str | None = None, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
        rows = self.db.execute("select r.body from receipt r join (select id, max(revision) m from receipt group by id) x "
                               "on r.id=x.id and r.revision=x.m")
        out = [json.loads(b) for (b,) in rows]
        return [r for r in out if (not industry or r["industry"] == industry)
                and (not start or r["day"] >= start) and (not end or r["day"] <= end)]

    def what_if(self, cfg: Config, start: str | None = None, end: str | None = None) -> list[dict[str, Any]]:
        """Reprices stored transactions with a draft config. Saves nothing."""
        days = [d for (d,) in self.db.execute("select distinct day from tx where industry=? order by day", (cfg.industry,))]
        out = []
        for day in days:
            if (start and day < start) or (end and day > end):
                continue
            txs = self._day(cfg.industry, day)
            totals = daily_usage(txs, cfg)
            out += [evaluate(t, cfg, totals) for t in txs]
        return out
