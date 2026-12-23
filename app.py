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

from typing import Literal
from fastapi import Depends, FastAPI, Request, Response, HTTPException
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field

import agent
import whatsapp
import storage
import tms

os.umask(0o077)
DB = os.getenv("DATABASE", "desk.db")
KEY = os.getenv("TMS_API_KEY", "")
OPS = os.getenv("OPS_TOKEN", "")
INTERVAL = int(os.getenv("REMINDER_SECONDS", "1800"))
keys = {}
locks = defaultdict(threading.RLock)
guard = threading.RLock()
db = storage.open_db(DB)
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
            "INSERT INTO chats(id,ref,data) VALUES(?,?,?) ON CONFLICT(id) DO UPDATE SET data=excluded.data",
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


started_at = time.monotonic()
workers = {}
stats = {"requests": 0, "server_errors": 0, "worker_errors": 0}
metrics_lock = threading.Lock()


backup_status = "off"


def backup_worker(stop):
    global backup_status
    while not stop.is_set():
        try:
            backup_status = storage.snapshot(db, DB).name
        except Exception as exc:
            backup_status = "failed"
            with metrics_lock:
                stats["worker_errors"] += 1
            print("Snapshot error", type(exc).__name__, flush=True)
        stop.wait(300 if backup_status == "failed" else 3600)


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
            with metrics_lock:
                stats["worker_errors"] += 1
            print("Worker error", type(err).__name__, flush=True)
        stop.wait(120 if poll else 10)


@asynccontextmanager
async def lifespan(app):
    stop = threading.Event()
    if isinstance(db, storage.Postgres) and os.getenv("DAILY_SNAPSHOT") == "1":
        workers["backup"] = threading.Thread(target=backup_worker, args=(stop,), daemon=True)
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
    if whatsapp.ready():
        workers["whatsapp"] = threading.Thread(target=wa.worker, args=(stop,), daemon=True)
    for poll in [True, False] if KEY else [False]:
        workers["poll" if poll else "reminders"] = threading.Thread(
            target=worker, args=(stop, poll), daemon=True)
    for thread in workers.values():
        thread.start()
    yield
    stop.set()


app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)


wa = whatsapp.Channel(db, guard, locks, load, save, log, deliver, digest(KEY))
wa.routes(app)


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


@app.middleware("http")
async def measure(request, call_next):
    status = 500
    try:
        response = await call_next(request)
        status = response.status_code
        return response
    finally:
        with metrics_lock:
            stats["requests"] += 1
            stats["server_errors"] += int(status >= 500)


@app.get("/livez")
def live():
    return {"status": "ok"}


@app.get("/healthz")
def health():
    try:
        with guard:
            db.execute("SELECT 1 FROM chats LIMIT 1").fetchone()
    except Exception:
        raise HTTPException(503, "Database unavailable") from None
    if any(not thread.is_alive() for thread in workers.values()):
        raise HTTPException(503, "Worker unavailable")
    return {
        "status": "ok",
        "database": "postgres" if isinstance(db, storage.Postgres) else "sqlite",
        "daily_snapshot": "verified" if backup_status.endswith(".db") else backup_status,
    }


@app.get("/")
@app.get("/chat")
def home():
    return FileResponse("index.html", headers={"Referrer-Policy": "no-referrer"})


@app.get("/api/chat/{cid}")
def chat(cid: str):
    c = load(cid)
    if c.get("wa_private") or wa.link(cid):
        raise HTTPException(409, "This conversation moved to WhatsApp.")
    return dict(
        brand=c["brand"],
        state=c["state"],
        events=[e for e in c["events"] if e["role"] != "Event"],
    )


@app.post("/api/chat/{cid}")
def send(cid: str, body: Message):
    with locks[cid]:
        if wa.link(cid) or load(cid).get("wa_private"):
            raise HTTPException(409, "Continue this conversation on WhatsApp.")
        return deliver(cid, body.text)


# The desk runs in one worker. Accounts persist, sessions end on restart.
db.execute("""CREATE TABLE IF NOT EXISTS staff(
    username TEXT PRIMARY KEY, role TEXT NOT NULL, salt TEXT NOT NULL,
    verifier TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1)""")
sessions = {}
attempts = []
cookie = "__Host-relay"
hash_slots = threading.BoundedSemaphore(3)


class Credentials(BaseModel):
    username: str = Field(pattern=r"^[a-zA-Z0-9._-]{3,48}$")
    password: str = Field(min_length=12, max_length=128)


class Setup(Credentials):
    token: str = Field(min_length=1, max_length=512)


class Member(Credentials):
    role: Literal["admin", "operator"]


class Password(BaseModel):
    current: str = Field(min_length=1, max_length=128)
    replacement: str = Field(min_length=12, max_length=128)


def derive(password, salt):
    with hash_slots:
        return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt), 600000).hex()


def protected(request: Request, response: Response):
    response.headers["Cache-Control"]="no-store"
    # Browsers cannot submit custom headers cross-origin without CORS approval.
    if (request.method != "GET" and request.headers.get("x-relay") != "desk") or request.headers.get("sec-fetch-site") == "cross-site":
        raise HTTPException(403)


def limit(name):
    now = time.monotonic()
    with guard:
        attempts[:] = [(u,t) for u,t in attempts if t > now-60]
        if len(attempts) >= 80 or sum(u == name for u,_ in attempts) >= 8:
            raise HTTPException(429, "Too many attempts. Wait a minute.")
        attempts.append((name,now))


def expire():
    now = time.monotonic()
    for key, (_,end) in list(sessions.items()):
        if end <= now:
            sessions.pop(key)


def revoke(name):
    for key, (user,_) in list(sessions.items()):
        if user == name:
            sessions.pop(key)


def auth(request: Request, _: None = Depends(protected)):
    key = digest(request.cookies.get(cookie,""))
    with guard:
        expire()
        if key in sessions:
            name = sessions[key][0]
            row = db.execute("SELECT role FROM staff WHERE username=? AND enabled=1",(name,)).fetchone()
            if row:
                return dict(username=name, role=row[0])
    raise HTTPException(401, "Session ended. Sign in again.")


def admin(user=Depends(auth)):
    if user["role"] != "admin":
        raise HTTPException(403, "Admin access required.")
    return user


def issue(response, name, role):
    raw = secrets.token_urlsafe(32)
    expire()
    sessions[digest(raw)] = (name, time.monotonic()+28800)
    response.set_cookie(cookie, raw, max_age=28800, secure=True, httponly=True, samesite="strict")
    return dict(username=name, role=role)


def create_staff(body,role,first=False):
    name=body.username.lower()
    salt=secrets.token_hex(16)
    verifier=derive(body.password,salt)
    with guard:
        if first and db.execute("SELECT 1 FROM staff LIMIT 1").fetchone():
            raise HTTPException(409,"Setup already completed.")
        try:
            db.execute("INSERT INTO staff(username,role,salt,verifier) VALUES(?,?,?,?)",
                       (name,role,salt,verifier))
        except sqlite3.IntegrityError:
            raise HTTPException(409,"Username already taken.")
    return name


@app.get("/api/session",dependencies=[Depends(protected)])
def session(request: Request):
    with guard:
        try:
            return dict(user=auth(request),setup=False)
        except HTTPException:
            return dict(user=None,setup=not bool(db.execute("SELECT 1 FROM staff LIMIT 1").fetchone()))


@app.post("/api/setup",dependencies=[Depends(protected)])
def setup(body: Setup,response: Response):
    limit("@setup")
    if not OPS or not secrets.compare_digest(body.token.encode(),OPS.encode()):
        raise HTTPException(403,"Invalid setup token.")
    name=create_staff(body,"admin",True)
    with guard:
        return issue(response,name,"admin")


@app.post("/api/login",dependencies=[Depends(protected)])
def login(body: Credentials,response: Response):
    name=body.username.lower()
    limit(name)
    with guard:
        row=db.execute("SELECT salt,verifier,role FROM staff WHERE username=? AND enabled=1",(name,)).fetchone()
    check=derive(body.password,row[0] if row else "00"*16)
    with guard:
        if not row or not secrets.compare_digest(check,row[1]) or not db.execute(
            "SELECT 1 FROM staff WHERE username=? AND enabled=1 AND verifier=?",(name,check)
        ).fetchone():
            raise HTTPException(401,"Incorrect username or password.")
        return issue(response,name,row[2])


@app.post("/api/logout",dependencies=[Depends(protected)])
def logout(request: Request,response: Response):
    with guard:
        sessions.pop(digest(request.cookies.get(cookie,"")),None)
    response.delete_cookie(cookie,secure=True,httponly=True,samesite="strict")
    return {"ok":True}


@app.post("/api/password")
def password(body: Password,response: Response,user=Depends(auth)):
    name=user["username"]
    limit(name)
    with guard:
        salt,old=db.execute("SELECT salt,verifier FROM staff WHERE username=?",(name,)).fetchone()
    if not secrets.compare_digest(derive(body.current,salt),old):
        raise HTTPException(403,"Current password is incorrect.")
    salt=secrets.token_hex(16)
    new=derive(body.replacement,salt)
    with guard:
        if not db.execute("UPDATE staff SET salt=?,verifier=? WHERE username=? AND verifier=? AND enabled=1",
                          (salt,new,name,old)).rowcount:
            raise HTTPException(409)
        revoke(name)
        return issue(response,name,user["role"])


@app.get("/api/team")
def team(user=Depends(admin)):
    with guard:
        return [dict(username=n,role=r,enabled=bool(e)) for n,r,e in
                db.execute("SELECT username,role,enabled FROM staff ORDER BY username")]


@app.post("/api/team")
def add_member(body: Member,user=Depends(admin)):
    return {"username":create_staff(body,body.role)}


@app.post("/api/team/{name}/{action}")
def access(name:str,action:Literal["enable","disable"],user=Depends(admin)):
    if name==user["username"]:
        raise HTTPException(409,"You cannot disable your own account.")
    with guard:
        if not db.execute("UPDATE staff SET enabled=? WHERE username=?",(int(action=="enable"),name)).rowcount:
            raise HTTPException(404)
        revoke(name)
    return {"ok":True}


@app.get("/api/system", dependencies=[Depends(admin)])
def system():
    result = health()
    with metrics_lock:
        result.update(stats)
    with guard:
        result["chats"] = db.execute("SELECT count(*) FROM chats").fetchone()[0]
        result["pending"] = db.execute("SELECT count(*) FROM wa_inbox WHERE state='new'").fetchone()[0]
        result["uncertain"] = db.execute("SELECT count(*) FROM wa_inbox WHERE state='uncertain'").fetchone()[0]
    result["snapshot"] = backup_status
    result["uptime_minutes"] = int((time.monotonic()-started_at)/60)
    result["workers"] = list(workers)
    result["imported"] = getattr(db, "imported", 0)
    return result


@app.post("/api/whatsapp/{cid}/pair", dependencies=[Depends(admin)])
def pair_whatsapp(cid: str, body: whatsapp.Pair):
    return wa.pair(cid, body.phone)


@app.post("/api/whatsapp/{cid}/disconnect", dependencies=[Depends(admin)])
def disconnect_whatsapp(cid: str):
    return wa.disconnect(cid)


def shipment_summary(c):
    # Only non-conversational fields are needed for analytics.
    outcome = c.get("outcome")
    return dict(
        **{k: c[k] for k in ("id", "brand", "awb", "reason", "lang", "state", "created")},
        waOnly=bool(c.get("wa_private")),
        ended=c.get("ended"),
        outcome=outcome,
        rescued=outcome in ("address", "payment-mode", "reattempt"),
        replied=any(e["role"] == "Customer" for e in c["events"]),
        sent=sum(e["role"] in ("Agent", "Desk") for e in c["events"]),
    )


@app.get("/api/ops", dependencies=[Depends(auth)])
def desk():
    linked = dict(wa.sql("SELECT cid,last_at FROM wa_links WHERE number IS NOT NULL"))
    data = [shipment_summary(c) for c in rows() if c["tenant"] == digest(KEY)]
    for row in data:
        row["whatsappUntil"] = linked[row["id"]] + 86370 if row["id"] in linked else None
    durations = [c["ended"] - c["created"] for c in data if c.get("ended")]
    rescued = sum(c["rescued"] for c in data)
    sent = sum(c["sent"] for c in data)
    price = float(os.getenv("INR_PER_MESSAGE", "0.50"))
    cost = round(price * sent / rescued, 2) if rescued else None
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
        price=price,
        whatsapp=whatsapp.ready(),
        list=data,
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
        if action in ("reply", "whatsapp") and c["state"] == "Human":
            if c.get("wa_private") and not wa.link(cid):
                raise HTTPException(409, "Reconnect WhatsApp to reply.")
            if bool(wa.link(cid)) != (action == "whatsapp"):
                raise HTTPException(409, "Channel changed. Review the chat before sending.")
            if re.search(agent.PROMISE, body.text, re.I):
                raise HTTPException(400, "Commercial promises are blocked")
            if wa.link(cid):
                if not wa.send(c, body.text):
                    raise HTTPException(502, "Send unconfirmed. Check WhatsApp before retrying.")
            log(c, "Desk", body.text)
        elif action in ("take", "release"):
            c["state"] = "Human" if action == "take" else "Open"
            c.pop("pending", None)
            log(c, "Event", "Assigned to " + c["state"])
        else:
            raise HTTPException(409)
        save(c)
    return {"ok": True}
