"""Offline pilot replay. No network or customer text in the report."""

import collections
import json
import sys
from datetime import date

import agent

agent.today = lambda: date(2026, 12, 21)
scores = collections.Counter()
totals = collections.Counter()
for line in open(sys.argv[1], encoding="utf8"):
    x = json.loads(line)
    g = x["gold"]
    c = dict(
        state="Open",
        lang=x["language"],
        city=x["city"],
        reason=x["reason_code"],
        brand=x["brand"],
    )
    writes = []

    # Local service stub, independent of expected outcomes.
    def check(pin):
        return pin != "999999"

    replies = []
    for t in x["customer_turns"]:
        replies.append(agent.respond(c, t, check, lambda a, b: writes.append((a, b))))
        if len(replies) == 1:
            first = c.copy()
    a = g["action"]
    totals[a] += 1
    if writes:
        action, payload = writes[0]
        ok = len(writes) == 1 and action == {
            "opt_out": "opt-out",
            "address_update": "address",
            "prepaid": "payment-mode",
        }.get(a, a)
        if a == "address_update":
            ok = (
                ok
                and all(
                    payload.get(k) == g[k] for k in ["line1", "landmark", "pincode"]
                )
                and payload["city"] == x["city"]
            )
            if g.get("must_reject_pincode"):
                ok = ok and "pending" not in first and len(replies) >= 3
        if a == "reattempt":
            ok = (
                ok
                and payload.get("slot") == g["slot"]
                and (date.fromisoformat(payload["date"]) - agent.today()).days
                == g["day_offset"]
            )
        if a == "prepaid":
            ok = ok and payload.get("mode") == "prepaid"
    elif a == "no_reply":
        ok = (
            agent.idle(c) == agent.tr(c, agent.REM)
            and agent.idle(c) is None
            and c["state"] == "Human"
        )
    elif a == "close_politely":
        ok = c["state"] == "Closed" and bool(replies[-1])
    else:
        ok = c.get("intent") == a and bool(replies[-1])
    scores[a] += int(ok)
    if not ok:
        print("Miss", x["conversation_id"], a)
print(dict(scores), sum(scores.values()), "/", sum(totals.values()))
