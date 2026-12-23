from __future__ import annotations
from pathlib import Path
from typing import Any
from fastapi import FastAPI, HTTPException
from fastapi.responses import FileResponse
from pydantic import BaseModel
from .config import Registry, parse
from .engine import Transaction, rollup
from .ledger import Ledger

ROOT = Path(__file__).resolve().parent.parent


class Draft(BaseModel):
    yaml: str


def create_app(ledger: Ledger, quality=None) -> FastAPI:
    app = FastAPI(title="Transaction ROI engine")

    def guard(fn):
        try:
            return fn()
        except LookupError as e:
            raise HTTPException(404, f"not found: {e}")
        except ValueError as e:
            raise HTTPException(422, str(e))

    @app.get("/")
    def home():
        return FileResponse(ROOT / "static" / "index.html")

    @app.post("/api/transactions")
    def ingest(items: list[Transaction]):
        return {"stored": guard(lambda: ledger.add(items)), "received": len(items)}

    @app.post("/api/transactions/{tx_id}/signals")
    def signal(tx_id: str, signals: dict[str, Any]):
        return guard(lambda: ledger.signal(tx_id, signals))

    @app.get("/api/transactions/{tx_id}")
    def history(tx_id: str):
        return guard(lambda: ledger.history(tx_id))

    @app.get("/api/transactions")
    def listing(industry: str | None = None, start: str | None = None, end: str | None = None,
                outcome: str | None = None, review: bool = False, limit: int = 200):
        rows = [r for r in ledger.receipts(industry, start, end)
                if (not outcome or r["outcome"] == outcome) and (not review or r["review"])]
        rows.sort(key=lambda r: r["net"])
        return {"total": len(rows), "rows": [{k: v for k, v in r.items() if k != "lines"} for r in rows[:limit]]}

    @app.get("/api/rollup")
    def grouped(by: str = "journey", industry: str | None = None, start: str | None = None, end: str | None = None):
        return guard(lambda: rollup(ledger.receipts(industry, start, end), by))

    @app.get("/api/configs")
    def configs():
        return [{"industry": i, "label": vs[-1].label, "versions": [
            {"version": v.version, "effective_from": v.effective_from.isoformat(), "note": v.note,
             "yaml": ledger.registry.source[(i, v.version)]} for v in vs]}
            for i, vs in ledger.registry.by_industry.items()]

    @app.post("/api/what-if")
    def what_if(draft: Draft, start: str | None = None, end: str | None = None):
        """Reprice history with a draft config and compare it with the latest version over the same days. Saves nothing."""
        def run():
            cfg = parse(draft.yaml)
            if cfg.industry not in ledger.registry.by_industry:
                raise ValueError(f"unknown industry '{cfg.industry}'")
            latest = ledger.registry.by_industry[cfg.industry][-1]
            now, new = ledger.what_if(latest, start, end), ledger.what_if(cfg, start, end)
            old = {r["id"]: r["outcome"] for r in now}
            return {"now": rollup(now, "industry"), "draft": rollup(new, "industry"),
                    "outcomes_changed": sum(old[r["id"]] != r["outcome"] for r in new)}
        return guard(run)

    @app.get("/api/quality")
    def accuracy():
        return quality() if quality else None

    return app
