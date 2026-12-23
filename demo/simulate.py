"""Makes 30 days of invented transactions for seven industries, with the true outcome kept aside.

The truth is never shown to the engine. It lets us measure how often the engine's outcome is right,
including two cases it should find hard: people who rephrase so much that the loop is missed, and
wrong outcomes that nobody ever reports.
"""
from __future__ import annotations
import random
from datetime import datetime, timedelta
from roi.engine import Event, Transaction

START, DAYS = datetime(2026, 11, 23), 30

# outcome mix: success, wrong, looped, errored, no_answer
SPEC = {
 "chatbot": dict(perday=26, channels=["Web chat", "WhatsApp", "App"], teams=["Support A", "Support B"], types={
    "order_status": dict(journey="After purchase", mix=(66, 7, 13, 5, 9), amount=(20, 180)),
    "refund_request": dict(journey="Returns", mix=(55, 11, 17, 5, 12), amount=(15, 160))}),
 "ecommerce": dict(perday=30, channels=["Web", "App"], teams=["Storefront", "Payments"], types={
    "add_to_cart": dict(journey="Browse to buy", mix=(80, 4, 0, 5, 11), amount=(15, 240)),
    "checkout": dict(journey="Browse to buy", mix=(68, 6, 0, 7, 19), amount=(25, 320))}),
 "insurance": dict(perday=12, channels=["Portal", "Email", "Branch"], teams=["Motor claims", "Health claims"], types={
    "claim_intake": dict(journey="Claim", mix=(80, 9, 0, 4, 7), amount=(300, 6000)),
    "claim_decision": dict(journey="Claim", mix=(74, 12, 0, 3, 11), amount=(300, 6000))}),
 "hospital": dict(perday=16, channels=["Front desk", "Phone", "App"], teams=["Outpatient", "Billing"], types={
    "appointment": dict(journey="Visit", mix=(76, 7, 0, 4, 13), amount=(20, 90)),
    "discharge_billing": dict(journey="Discharge", mix=(72, 15, 0, 4, 9), amount=(400, 7000))}),
 "supply_chain": dict(perday=14, channels=["Warehouse", "Supplier portal"], teams=["North hub", "South hub"], types={
    "shipment": dict(journey="Order to delivery", mix=(82, 6, 0, 4, 8), amount=(200, 3000)),
    "purchase_order": dict(journey="Procure", mix=(78, 11, 0, 3, 8), amount=(200, 3000))}),
 "voice": dict(perday=18, channels=["Phone"], teams=["Inbound East", "Inbound West"], types={
    "inbound_call": dict(journey="Support call", mix=(61, 8, 15, 7, 9), amount=(20, 150))}),
 "services": dict(perday=4, channels=["Client portal", "Email"], teams=["Advisory", "Research"], types={
    "deliverable": dict(journey="Engagement", mix=(78, 13, 0, 3, 6), amount=(350, 1500))}),
}
OUTCOMES = ("success", "wrong", "looped", "errored", "no_answer")
ASKS = {
 "order_status": ["Where is my order?", "where is my order", "I asked where my order is", "wheres my order??", "Can you tell me where my order is", "still no idea where my order is"],
 "refund_request": ["I want a refund for this", "I want my refund", "how do I get a refund for this", "please refund this order", "I just want the refund", "refund this please"],
 "inbound_call": ["I need to change my booking date", "change my booking date please", "I said change the booking date", "the date of my booking, change it", "I want to change my booking date"],
}
REPHRASED = ["Any news on the parcel?", "It should have come Tuesday", "Is anyone looking into this", "This is not what I asked", "Can a person help me"]
FOLLOW = ["Thanks", "The one from last week", "Yes that one", "By card", "It is number 48213", "Great"]


def _usage(ind: str, kind: str, rng: random.Random, outcome: str) -> list[Event]:
    u = rng.uniform
    slow = {"success": 1, "wrong": 1.3, "looped": 1, "errored": 0.7, "no_answer": 0.8}[outcome]
    if ind == "ecommerce":
        base = {"compute_seconds": u(.6, 2.5), "api_calls": rng.randint(2, 9)}
        steps = [Event(step="page and price", usage=base)]
        if outcome == "wrong" or rng.random() < .05:
            steps.append(Event(step="support fixes it", usage={"support_minutes": u(4, 12)}))
        return steps
    if ind == "insurance":
        m = u(6, 14) if kind == "claim_intake" else u(16, 38)
        return [Event(step="read documents", usage={"document_pages": rng.randint(4, 30), "llm_input_tokens": rng.randint(6000, 40000), "llm_output_tokens": rng.randint(300, 1500), "compute_seconds": u(8, 40)}),
                Event(step="adjuster", usage={"adjuster_minutes": m * slow})]
    if ind == "hospital":
        m = u(3, 9) if kind == "appointment" else u(12, 30)
        return [Event(step="front desk", usage={"clerk_minutes": m * slow, "compute_seconds": u(2, 9)}), Event(step="reminder", usage={"sms": rng.randint(1, 3)})]
    if ind == "supply_chain":
        return [Event(step="plan", usage={"planner_minutes": u(4, 16) * slow, "compute_seconds": u(3, 14)}), Event(step="scan", usage={"scans": rng.randint(4, 40)})]
    if ind == "services":
        return [Event(step="draft", usage={"consultant_minutes": u(110, 300) * slow, "llm_input_tokens": rng.randint(20000, 160000), "llm_output_tokens": rng.randint(2000, 12000)}),
                Event(step="review", usage={"reviewer_minutes": u(15, 50)})]
    raise KeyError(ind)


def _talk(ind: str, kind: str, rng: random.Random, outcome: str) -> list[Event]:
    if outcome == "looped":
        hard = rng.random() < .15  # rephrases beyond recognition: the engine should miss some of these
        asks = [ASKS[kind][0]] + rng.sample(REPHRASED if hard else ASKS[kind][1:], rng.randint(2, 4))
    else:
        asks = [rng.choice(ASKS[kind])] + rng.sample(FOLLOW, rng.randint(0, 3))
        if rng.random() < .04:  # someone who repeats once or twice but is then helped
            asks += rng.sample(ASKS[kind], 2)
    events = []
    for m in asks:
        use = {"llm_input_tokens": rng.randint(1800, 7000), "llm_output_tokens": rng.randint(90, 420)}
        use.update({"call_minutes": rng.uniform(.5, 1.6)} if ind == "voice" else {"compute_seconds": rng.uniform(1, 4)})
        if rng.random() < .05:
            events.append(Event(step="reply timed out", usage=use, error=True))
            events.append(Event(step="retry", usage=use, retry=True, message=m))
        else:
            events.append(Event(step="reply", usage=use, message=m))
    if rng.random() < {"success": .12, "wrong": .3, "looped": .5, "errored": .1, "no_answer": .15}[outcome]:
        events.append(Event(step="handed to a person", usage={"agent_minutes": rng.uniform(3, 11)}))
    return events


def generate(seed: int = 7) -> tuple[list[Transaction], dict[str, str], list[tuple[str, dict]]]:
    """Returns transactions, the hidden truth, and signals that arrive days later."""
    rng = random.Random(seed)
    txs, truth, late = [], {}, []
    for ind, s in SPEC.items():
        n = 0
        for d in range(DAYS):
            day = START + timedelta(days=d)
            for _ in range(max(1, round(s["perday"] * (0.7 if day.weekday() >= 5 else 1) * rng.uniform(.85, 1.15)))):
                kind = rng.choice(list(s["types"]))
                t = s["types"][kind]
                channel = rng.choice(s["channels"])
                mix = list(t["mix"])
                if channel == "WhatsApp":  # planted problem for the dashboard to find: this channel loops far more
                    mix[2] *= 3
                outcome = rng.choices(OUTCOMES, mix)[0]
                n += 1
                tid = f"{ind[:3].upper()}-{n:05d}"
                events = _talk(ind, kind, rng, outcome) if kind in ASKS else _usage(ind, kind, rng, outcome)
                if outcome == "errored":
                    events.append(Event(step="system error", usage={}, error=True))
                done = {"chatbot": "resolved", "voice": "resolved", "insurance": "decided"}.get(ind, "completed")
                undone = {"chatbot": "reopened", "voice": "reopened", "insurance": "overturned"}.get(ind, "corrected")
                sig = {"amount": round(rng.uniform(*t["amount"]), 2)}
                if outcome in ("success", "wrong"):
                    sig[done] = True
                elif outcome == "no_answer":
                    if rng.random() > .15:  # sometimes nobody records how it ended
                        sig[done] = False
                elif outcome == "looped" and rng.random() < .4:
                    sig[done] = True  # the bot marks its own loop as resolved
                if outcome == "wrong" and rng.random() > .18:  # the rest are never reported
                    late.append((tid, {undone: True}))
                txs.append(Transaction(id=tid, industry=ind, type=kind, journey=t["journey"], channel=channel,
                                       team=rng.choice(s["teams"]), at=day + timedelta(hours=rng.randint(8, 20), minutes=rng.randint(0, 59)),
                                       events=events, signals=sig))
                truth[tid] = outcome
    return txs, truth, late


def score(receipts: list[dict], truth: dict[str, str]) -> dict:
    table = {t: {p: 0 for p in OUTCOMES} for t in OUTCOMES}
    for r in receipts:
        if r["id"] in truth:
            table[truth[r["id"]]][r["outcome"]] += 1
    total = sum(map(sum, (row.values() for row in table.values())))
    per = {}
    for c in OUTCOMES:
        got, real = sum(table[t][c] for t in OUTCOMES), sum(table[c].values())
        per[c] = {"precision": table[c][c] / got if got else None, "recall": table[c][c] / real if real else None, "real": real}
    return {"table": table, "accuracy": sum(table[c][c] for c in OUTCOMES) / total, "per_outcome": per, "total": total}
