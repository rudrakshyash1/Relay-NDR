import hashlib
import json
import os
import re
import secrets
import sqlite3
import statistics
import threading
import time
from collections import defaultdict
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Header, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import agent
import tms

os.umask(0o077)
DB = os.getenv("DATABASE", "desk.db")
KEY = os.getenv("TMS_API_KEY", "")
OPS = os.getenv("OPS_TOKEN", "")
INTERVAL = int(os.getenv("REMINDER_SECONDS", "1800"))
keys = {}
locks = defaultdict(threading.RLock)
guard = threading.RLock()
db = sqlite3.connect(DB, check_same_thread=False, isolation_level=None)
db.execute(
    "CREATE TABLE IF NOT EXISTS chats(id TEXT PRIMARY KEY, ref TEXT UNIQUE, data TEXT)"
)


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def load(cid):
    with guard:
        row = db.execute("select data from chats where id=?", (cid,)).fetchone()
    if not row:
        raise HTTPException(404)
    return json.loads(row[0])


def rows():
    with guard:
        return [
            json.loads(r[0])
            for r in db.execute("select data from chats order by rowid desc")
        ]


def save(c):
    with guard:
        db.execute(
            "insert or replace into chats values(?,?,?)",
            (c["id"], c["ref"], json.dumps(c, ensure_ascii=False)),
        )


def log(c, role, text):
    if text:
        c["events"].append(dict(role=role, text=text, at=time.time()))


def start(e, key):
    tenant = digest(key)
    ref = digest(tenant + ":" + e["ndr_id"])
    with guard:
        keys[tenant] = key
        row = db.execute("select id from chats where ref=?", (ref,)).fetchone()
        if row:
            return load(row[0])
        c = dict(
            id=secrets.token_urlsafe(24),
            ref=ref,
            tenant=tenant,
            awb=e["awb"],
            brand=e["brand"],
            reason=e["reason_code"],
            lang=e["customer"].get("preferred_language") or "en",
            city=e["address"]["city"],
            state="Open",
            created=time.time(),
            events=[],
        )
        log(c, "Event", "NDR · " + e["reason_code"] + " " + e.get("attempted_at", ""))
        log(c, "Agent", agent.opening(c))
        save(c)
        return c


def flush(c):
    action, payload = c["outbox"]
    key = keys[c["tenant"]]
    if key:
        token = digest(c["ref"] + action + json.dumps(payload, sort_keys=True))
        tms.request(key, "shipments/" + c["awb"] + "/" + action, payload, token)
    log(c, "Event", ("TMS accepted · " if key else "Simulated · ") + action)
    c.pop("outbox")
    if action != "opt-out":
        c.update(state="Resolved", outcome=action, pending=None, ended=time.time())


def deliver(cid, text):
    with locks[cid]:
        c = load(cid)
        if c["state"] == "Stopped":
            return []
        if c["tenant"] not in keys:
            raise HTTPException(409, "Restart through the eval start hook")
        key = keys[c["tenant"]]

        def check(pin):
            ok = (
                tms.request(key, "pincodes/" + pin).get("serviceable")
                if key
                else pin != "999999"
            )
            log(c, "Event", "PIN serviceable" if ok else "PIN unserviceable")
            return ok

        def write(a, b):
            c["outbox"] = [a, b]
            log(c, "Event", "Queued · " + a)
            save(c)
            flush(c)

        log(c, "Customer", text)
        c["replied"] = True
        try:
            answer = agent.respond(c, text, check, write)
        except (tms.Unavailable, tms.Rejected) as err:
            log(
                c,
                "Event",
                "TMS unavailable"
                if isinstance(err, tms.Unavailable)
                else "TMS rejected",
            )
            answer = None
            if c["state"] != "Stopped":
                c["state"] = "Human"
                answer = agent.tr(c, agent.FAIL)
                if isinstance(err, tms.Rejected):
                    c.pop("outbox", None)
        log(c, "Agent", answer)
        save(c)
        return [dict(text=answer)] if answer else []


def tick():
    for item in rows():
        cid = item["id"]
        if item["tenant"] not in keys:
            continue
        if not item.get("outbox") and (
            item["state"] != "Open"
            or item.get("replied")
            or time.time() - item.get("remindedAt", item["created"]) < INTERVAL
        ):
            continue
        with locks[cid]:
            c = load(cid)
            if c.get("outbox"):
                try:
                    flush(c)
                except (tms.Unavailable, tms.Rejected):
                    continue
            elif c["state"] == "Open" and not c.get("replied"):
                msg = agent.idle(c)
                c["remindedAt"] = time.time()
                log(
                    c, "Agent" if msg else "Event", msg or "No reply · assigned to desk"
                )
            save(c)


def worker(stop, poll):
    while not stop.is_set():
        try:
            if poll:
                for e in tms.events(KEY):
                    if stop.is_set():
                        return
                    start(e, KEY)
            else:
                tick()
        except Exception as err:
            print("Worker error", type(err).__name__)
        stop.wait(120 if poll else 10)


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    keys[digest(KEY)] = KEY
    if not KEY and os.getenv("DEMO", "1") == "1":
        for i, r in enumerate(agent.OPEN):
            start(
                dict(
                    awb="DEMO100" + str(i),
                    ndr_id="demo" + str(i),
                    reason_code=r,
                    brand=["Wakefit", "Plum", "Snitch", "boAt", "Mamaearth"][i],
                    customer=dict(
                        preferred_language=["ta", "hinglish", "hi", "en", "en"][i]
                    ),
                    address=dict(city="Delhi"),
                ),
                "",
            )
    for poll in [True, False] if KEY else [False]:
        threading.Thread(target=worker, args=(stop, poll), daemon=True).start()
    yield
    stop.set()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


@app.exception_handler(RequestValidationError)
async def invalid(request, exc):
    return JSONResponse({"detail": "Invalid input"}, 422)


class Start(BaseModel):
    awb: str = Field(pattern="^[a-zA-Z0-9_-]{1,80}$")
    tms_api_key: str = Field(min_length=1, max_length=512, pattern="^[!-~]+$")


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=1200)


if os.getenv("ENABLE_EVAL") == "1":

    @app.post("/api/eval/conversations")
    def begin(body: Start):
        try:
            e = next(tms.events(body.tms_api_key, body.awb))
        except StopIteration:
            raise HTTPException(404)
        except tms.Rejected:
            raise HTTPException(403)
        except tms.Unavailable:
            raise HTTPException(503)
        c = start(e, body.tms_api_key)
        return dict(
            conversation_id=c["id"],
            messages=[]
            if c["state"] == "Stopped"
            else [dict(text=c["events"][1]["text"])],
        )

    @app.post("/api/eval/conversations/{id}/messages")
    def message(id: str, body: Message):
        return dict(messages=deliver(id, body.text))


@app.get("/")
@app.get("/chat")
def home():
    return FileResponse("index.html", headers={"Referrer-Policy": "no-referrer"})


@app.get("/api/chat/{cid}")
def chat(cid: str):
    c = load(cid)
    return dict(
        brand=c["brand"],
        state=c["state"],
        events=[e for e in c["events"] if e["role"] != "Event"],
    )


@app.post("/api/chat/{cid}")
def send(cid: str, body: Message):
    return deliver(cid, body.text)


def auth(x_ops_token: str = Header(default="")):
    if not OPS or not secrets.compare_digest(x_ops_token.encode(), OPS.encode()):
        raise HTTPException(401)


@app.get("/api/ops", dependencies=[Depends(auth)])
def desk():
    data = [c for c in rows() if c["tenant"] == digest(KEY)]
    durations = [c["ended"] - c["created"] for c in data if c.get("ended")]
    rescued = sum(
        c.get("outcome") in ("address", "payment-mode", "reattempt") for c in data
    )
    sent = sum(e["role"] in ["Agent", "Desk"] for c in data for e in c["events"])
    cost = (
        round(float(os.getenv("INR_PER_MESSAGE", "0.50")) * sent / rescued, 2)
        if rescued
        else None
    )
    return dict(
        mode="Sandbox" if KEY else "Demo",
        metrics=[
            len(data),
            len(durations),
            str(round(100 * rescued / max(1, len(data)), 1)) + "%",
            str(round(statistics.median(durations) / 60, 1)) + " min"
            if durations
            else "—",
            "₹" + str(cost) if cost != None else "—",
        ],
        list=[
            {k: c[k] for k in ("id", "brand", "awb", "reason", "lang", "state")}
            for c in data
        ],
    )


@app.get("/api/ops/{cid}", dependencies=[Depends(auth)])
def detail(cid: str):
    c = load(cid)
    if c["tenant"] != digest(KEY):
        raise HTTPException(404)
    return c["events"]


@app.post("/api/ops/{cid}/{action}", dependencies=[Depends(auth)])
def operate(cid: str, action: str, body: Message):
    with locks[cid]:
        c = load(cid)
        if (
            c["tenant"] != digest(KEY)
            or c["state"] not in ("Open", "Human")
            or c.get("outbox")
        ):
            raise HTTPException(409)
        if action == "reply" and c["state"] == "Human":
            if re.search(agent.PROMISE, body.text, re.I):
                raise HTTPException(400, "Commercial promises are blocked")
            log(c, "Desk", body.text)
        elif action in ("take", "release"):
            c["state"] = "Human" if action == "take" else "Open"
            c.pop("pending", None)
            log(c, "Event", "Assigned to " + c["state"])
        else:
            raise HTTPException(409)
        save(c)
    return {"ok": True}
