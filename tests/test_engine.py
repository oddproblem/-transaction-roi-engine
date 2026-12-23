from datetime import date, datetime
from pathlib import Path
import re
import pytest
from fastapi.testclient import TestClient
from roi.api import create_app
from roi.config import Registry, parse
from roi.engine import Event, Transaction, evaluate, rollup
from roi.ledger import Ledger
from roi.loops import repeated, similarity

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture
def ledger():
    return Ledger(Registry(ROOT / "configs"))


def chat(id="T1", day=1, messages=("Where is my order?",), signals=None, **kw):
    ev = [Event(step="reply", usage={"llm_input_tokens": 1000, "llm_output_tokens": 100, "compute_seconds": 2}, message=m) for m in messages]
    return Transaction(id=id, industry="chatbot", type="order_status", at=datetime(2026, 12, day, 10), journey="J", channel="web",
                       team="A", events=ev + kw.get("extra", []), signals={"amount": 50, "resolved": True} if signals is None else signals)


def test_success_is_priced_line_by_line(ledger):
    r = evaluate(chat(), ledger.registry.in_force("chatbot", date(2026, 12, 1)), {})
    assert r["outcome"] == "success"
    assert r["cost"] == pytest.approx(1000 * 3e-6 + 100 * 15e-6 + 2 * 0.00012)
    assert r["net"] == pytest.approx(4.5 - r["cost"])
    assert r["roi"] == pytest.approx(r["net"] / r["cost"])


def test_loop_beats_the_bots_own_claim_of_success_and_is_sent_to_review(ledger):
    r = evaluate(chat(messages=["Where is my order?", "where is my order", "wheres my order??"]),
                 ledger.registry.in_force("chatbot", date(2026, 12, 1)), {})
    assert r["outcome"] == "looped" and "disagree" in r["review"]
    assert r["penalty"] == 4 + 2 * 3
    assert r["waste"] == pytest.approx(r["cost"] * 2 / 3)  # everything from the second ask onward


def test_different_questions_are_not_a_loop():
    assert repeated(["Where is my order?", "Can I pay by card?", "Do you ship to Goa?"], 0.45)[0] == 1
    assert similarity("where is my order", "wheres my order??") > 0.45


def test_no_matching_rule_goes_to_review(ledger):
    r = evaluate(chat(signals={"amount": 5}), ledger.registry.in_force("chatbot", date(2026, 12, 1)), {})
    assert r["outcome_code"] == "unknown" and r["review"] == "No rule matched"


def test_old_transactions_keep_old_prices(ledger):
    ledger.add([chat("OLD", 9), chat("NEW", 10)])
    old, new = ledger.history("OLD")[-1], ledger.history("NEW")[-1]
    assert (old["config_version"], new["config_version"]) == (1, 2)
    assert old["cost"] > new["cost"]


def test_late_signal_turns_success_into_wrong_and_keeps_history(ledger):
    ledger.add([chat("A")])
    ledger.signal("A", {"reopened": True})
    h = ledger.history("A")
    assert [x["outcome"] for x in h] == ["success", "wrong"]
    assert h[1]["reason"] == "Late signal: reopened"
    assert h[1]["review"] is None  # a reopened ticket is firm evidence, so nobody needs to check it
    assert len(ledger.receipts()) == 1  # totals use the latest revision only


def test_shared_bill_is_fully_attributed(ledger):
    ledger.add([chat(f"S{i}", messages=["Where is my order?"] * (1 + i % 2)) for i in range(7)])
    shared = sum(line["amount"] for r in ledger.receipts() for line in r["lines"] if line["shared"])
    assert shared == pytest.approx(ledger.registry.in_force("chatbot", date(2026, 12, 1)).shared_pools["platform"].monthly / 31)


def test_same_transaction_twice_counts_once(ledger):
    assert ledger.add([chat("A")]) == 1
    assert ledger.add([chat("A")]) == 0
    assert len(ledger.history("A")) == 1


def test_group_roi_is_total_over_total():
    base = dict(industry="x", journey="j", channel="c", team="t", type_label="k", outcome="success", day="2026-12-01",
                infra=0, labour=0, waste=0, penalty=0)
    rows = [{**base, "cost": 1, "value": 11, "net": 10}, {**base, "cost": 99, "value": 99, "net": 0}]
    assert rollup(rows, "journey")[0]["roi"] == pytest.approx(0.1)  # the average of the two ratios would say 5.0


def test_zero_cost_has_no_ratio(ledger):
    t = chat()
    t.events = []
    assert evaluate(t, ledger.registry.in_force("chatbot", date(2026, 12, 1)), {})["roi"] is None


def test_bad_input_is_rejected_before_anything_is_stored(ledger):
    bad = chat("BAD", extra=[Event(step="x", usage={"unicorn_minutes": 1})])
    with pytest.raises(ValueError, match="unicorn_minutes"):
        ledger.add([chat("OK"), bad])
    assert ledger.receipts() == []


@pytest.mark.parametrize("change, message", [
    (("allocate_by: compute_seconds", "allocate_by: nope"), "unknown driver"),
    (("class: wrong", "class: sort_of_wrong"), "class"),
    (("industry: chatbot", "industry: chatbot\nsurprise: 1"), "surprise"),
])
def test_config_mistakes_are_caught(change, message):
    text = (ROOT / "configs/chatbot/v1.yaml").read_text().replace(*change)
    with pytest.raises(ValueError, match=message):
        parse(text)


def test_versions_cannot_be_overwritten(ledger):
    with pytest.raises(ValueError, match="never edited"):
        ledger.registry.add((ROOT / "configs/chatbot/v1.yaml").read_text())


def test_new_industry_needs_only_a_file(ledger):
    text = (ROOT / "configs/hospital/v1.yaml").read_text().replace("industry: hospital", "industry: dental")
    ledger.registry.add(text)
    ledger.add([Transaction(id="D1", industry="dental", type="appointment", at=datetime(2026, 12, 1), journey="Visit", channel="app",
                            team="Desk", events=[Event(step="desk", usage={"clerk_minutes": 5})], signals={"completed": True})])
    assert ledger.history("D1")[-1]["outcome"] == "success"


def test_engine_code_names_no_industry(ledger):
    code = " ".join(p.read_text().lower() for p in (ROOT / "roi").glob("*.py"))
    assert [i for i in ledger.registry.by_industry if re.search(rf"\b{i}\b", code)] == []


def test_api_end_to_end(ledger):
    c = TestClient(create_app(ledger))
    assert c.post("/api/transactions", json=[chat("A").model_dump(mode="json")]).json() == {"stored": 1, "received": 1}
    assert c.post("/api/transactions/A/signals", json={"reopened": True}).json()["outcome"] == "wrong"
    assert c.get("/api/rollup?by=channel").json()[0]["penalty"] == 5
    assert c.get("/api/rollup?by=nonsense").status_code == 422
    assert c.get("/api/transactions/none").status_code == 404
    draft = (ROOT / "configs/chatbot/v1.yaml").read_text().replace("penalty: {fixed: 5.0}", "penalty: {fixed: 50}").replace("penalty: {fixed: 5}", "penalty: {fixed: 50}")
    out = c.post("/api/what-if", json={"yaml": draft}).json()
    assert out["draft"][0]["penalty"] == 50 and out["now"][0]["penalty"] == 5
    assert ledger.history("A")[-1]["penalty"] == 5  # what-if saved nothing
