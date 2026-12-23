"""python -m demo.run  ->  http://127.0.0.1:8000 with 30 days of invented data."""
from pathlib import Path
import uvicorn
from roi.api import create_app
from roi.config import Registry
from roi.ledger import Ledger
from .simulate import generate, score


def build():
    ledger = Ledger(Registry(Path(__file__).resolve().parent.parent / "configs"))
    txs, truth, late = generate()
    ledger.add(txs)
    for tid, sig in late:  # tickets reopened, claims overturned, orders returned
        ledger.signal(tid, sig)
    return ledger, truth


if __name__ == "__main__":
    ledger, truth = build()
    uvicorn.run(create_app(ledger, lambda: score(ledger.receipts(), truth)), host="127.0.0.1", port=8000, log_level="warning")
