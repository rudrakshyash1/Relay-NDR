"""Customer-initiated WhatsApp Cloud API channel for a single Relay worker."""
import hashlib
import hmac
import http.client
import json
import os
import re
import secrets
import threading
import time

from fastapi import HTTPException, Request
from fastapi.responses import PlainTextResponse
from pydantic import BaseModel, Field

import agent

SECRET = os.getenv("WA_APP_SECRET", "")
VERIFY = os.getenv("WA_VERIFY_TOKEN", "")
PHONE = os.getenv("WA_PHONE_NUMBER_ID", "")
TOKEN = os.getenv("WA_ACCESS_TOKEN", "")
VERSION = os.getenv("WA_GRAPH_VERSION", "")
ENABLED = os.getenv("WA_ENABLED") == "1"
PATH = "/webhooks/whatsapp"
WINDOW = 86400
lock = threading.RLock()


def ready():
    return bool(ENABLED and SECRET and VERIFY and TOKEN and
                re.fullmatch(r"[0-9]{5,25}", PHONE) and
                re.fullmatch(r"v[0-9]{1,3}\.0", VERSION))


class Pair(BaseModel):
    phone: str = Field(pattern=r"^[1-9][0-9]{6,14}$")


def fingerprint(value):
    return hmac.new(SECRET.encode(), value.encode(), hashlib.sha256).hexdigest()


def post_text(number, text):
    client = http.client.HTTPSConnection("graph.facebook.com", timeout=10)
    try:
        payload = dict(messaging_product="whatsapp", to=number, type="text",
                       text=dict(body=text, preview_url=False))
        client.request("POST", f"/{VERSION}/{PHONE}/messages", json.dumps(payload),
                       {"Content-Type": "application/json", "Authorization": "Bearer " + TOKEN})
        response = client.getresponse()
        if response.status not in (200, 201):
            return None
        return json.loads(response.read(65536))["messages"][0]["id"]
    finally:
        client.close()


def extract(payload):
    if not isinstance(payload, dict) or payload.get("object") != "whatsapp_business_account":
        return
    for entry in payload.get("entry", []):
        for change in entry.get("changes", []):
            value = change.get("value", {})
            if change.get("field") != "messages" or value.get("metadata", {}).get("phone_number_id") != PHONE:
                continue
            for msg in value.get("messages", []):
                if msg.get("type") != "text":
                    continue
                body = msg.get("text", {}).get("body", "").strip()
                number, mid = msg.get("from", ""), msg.get("id", "")
                stamp = int(msg.get("timestamp", 0))
                if (re.fullmatch(r"[1-9][0-9]{6,14}", number) and mid and
                        0 < len(body) <= 1200 and -60 <= time.time()-stamp < WINDOW):
                    yield mid, number, stamp, body
            for status in value.get("statuses", []):
                if status.get("status") in ("sent", "delivered", "read", "failed") and status.get("id"):
                    yield status["id"] + ":" + status["status"], "", 0, status["status"]


class Channel:
    def __init__(self, db, guard, locks, load, save, log, deliver, tenant):
        self.db, self.guard, self.locks = db, guard, locks
        self.load, self.save, self.log, self.deliver = load, save, log, deliver
        self.tenant = tenant
        with guard:
            db.executescript("""
            CREATE TABLE IF NOT EXISTS wa_links(
                cid TEXT PRIMARY KEY, sender TEXT UNIQUE, code TEXT UNIQUE,
                expires INTEGER, number TEXT, last_at INTEGER DEFAULT 0);
            CREATE TABLE IF NOT EXISTS wa_inbox(
                mid TEXT PRIMARY KEY, number TEXT, stamp INTEGER, body TEXT, state TEXT);
            CREATE TABLE IF NOT EXISTS wa_out(mid TEXT PRIMARY KEY,cid TEXT,status TEXT);
            UPDATE wa_inbox SET state='uncertain',number=NULL,body=NULL WHERE state='working';
            """)

    def sql(self, query, params=()):
        with self.guard:
            cursor = self.db.execute(query, params)
            return cursor.fetchall() if cursor.description else []

    def link(self, cid):
        rows = self.sql("SELECT number,last_at FROM wa_links WHERE cid=? AND number IS NOT NULL", (cid,))
        return rows[0] if rows else None

    def pair(self, cid, number):
        with lock, self.locks[cid]:
            c = self.load(cid)
            if c["tenant"] != self.tenant or c["state"] not in ("Open", "Human") or c.get("outbox"):
                raise HTTPException(409, "Select an active shipment.")
            if not ready():
                raise HTTPException(503, "WhatsApp is not enabled.")
            self.sql("DELETE FROM wa_links WHERE number IS NULL AND expires<=?", (time.time(),))
            sender = fingerprint(number)
            if self.sql("SELECT 1 FROM wa_links WHERE (cid=? OR sender=?) AND number IS NOT NULL", (cid,sender)):
                raise HTTPException(409, "Disconnect the existing WhatsApp chat first.")
            code = secrets.token_hex(8)
            self.sql("DELETE FROM wa_links WHERE number IS NULL AND (cid=? OR sender=?)", (cid,sender))
            self.sql("INSERT INTO wa_links(cid,sender,code,expires) VALUES(?,?,?,?)",
                     (cid, sender, fingerprint(code), int(time.time())+600))
            return {"code":"JOIN "+code}

    def disconnect(self, cid):
        with lock, self.locks[cid]:
            c = self.load(cid)
            if c["tenant"] != self.tenant:
                raise HTTPException(404)
            if not self.sql("SELECT 1 FROM wa_links WHERE cid=?", (cid,)):
                raise HTTPException(404)
            self.sql("DELETE FROM wa_links WHERE cid=?", (cid,))
            c.pop("pending", None)
            self.log(c,"Event","WhatsApp disconnected")
            self.save(c)
        return {"ok": True}

    def send(self, c, text):
        link = self.link(c["id"])
        if (not ready() or not link or c["state"] == "Stopped" or
                time.time() >= link[1]+WINDOW-30):
            raise HTTPException(409, "WhatsApp unavailable. Wait for a new inbound message.")
        try:
            mid = post_text(link[0], text)
        except (OSError, ValueError, KeyError, TypeError, IndexError, http.client.HTTPException):
            mid = None
        if mid:
            self.sql("INSERT INTO wa_out(mid,cid,status) VALUES(?,?,?) ON CONFLICT(mid) DO NOTHING", (mid,c["id"],"accepted"))
        self.log(c, "Event", "WhatsApp · accepted" if mid else "WhatsApp · send failed or unconfirmed")
        self.save(c)
        return bool(mid)

    def receive(self, mid, number, stamp, body):
        if not number:
            ref = mid.rsplit(":",1)[0]
            rows = self.sql("SELECT cid,status FROM wa_out WHERE mid=?", (ref,))
            if not rows:
                return
            cid, previous = rows[0]
            order = ["accepted","sent","delivered","read"]
            if previous == "failed" or (body != "failed" and order.index(body)<=order.index(previous)):
                return
            with self.locks[cid]:
                c = self.load(cid)
                self.sql("UPDATE wa_out SET status=? WHERE mid=?", (body,ref))
                self.log(c,"Event","WhatsApp · "+body)
                self.save(c)
            return
        if not ready() or time.time()-stamp>=WINDOW-30:
            return
        join = re.fullmatch(r"join\s+([a-f0-9]{16})", body.lower())
        with lock:
            links = self.sql("SELECT cid,code,expires,last_at FROM wa_links WHERE sender=?", (fingerprint(number),))
            if not links:
                return
            cid, code, expires, last = links[0]
            with self.locks[cid]:
                c = self.load(cid)
                if c["tenant"] != self.tenant or c["state"] not in ("Open","Human"):
                    return
                if code:
                    if not join or expires<=time.time() or not secrets.compare_digest(code,fingerprint(join[1])):
                        return
                    self.sql("UPDATE wa_links SET code=NULL,number=?,last_at=? WHERE cid=?", (number,stamp,cid))
                    c.pop("pending",None)
                    c["wa_private"] = True
                    c["replied"] = True
                    self.log(c,"Event","WhatsApp · customer connected")
                    self.save(c)
                    welcome = agent.opening(c) if c["state"] == "Open" else "Connected to the delivery desk. How can we help?"
                    self.log(c,"Agent",welcome)
                    self.send(c,welcome)
                    return
                if join or body.lower().startswith("join "):
                    return
                if stamp < last and not re.search(agent.STOP,body.lower()):
                    return
                self.sql("UPDATE wa_links SET last_at=? WHERE cid=?", (max(stamp,last),cid))
                for reply in self.deliver(cid,body):
                    self.send(self.load(cid),reply["text"])
                if self.load(cid)["state"]=="Stopped":
                    self.sql("DELETE FROM wa_links WHERE cid=?", (cid,))

    def process(self):
        rows = self.sql("SELECT mid,number,stamp,body FROM wa_inbox WHERE state='new' ORDER BY rowid LIMIT 1")
        if not rows:
            return False
        mid = rows[0][0]
        self.sql("UPDATE wa_inbox SET state='working' WHERE mid=?", (mid,))
        state = "done"
        try:
            self.receive(*rows[0])
        except Exception as exc:
            state = "uncertain"
            print("WhatsApp processing error", type(exc).__name__)
        finally:
            self.sql("UPDATE wa_inbox SET state=?,number=NULL,body=NULL WHERE mid=?", (state,mid))
        return True

    def worker(self, stop):
        while not stop.is_set():
            if not self.process():
                stop.wait(1)

    def routes(self, app):
        @app.get(PATH)
        def verify(request: Request):
            q = request.query_params
            if (not VERIFY or q.get("hub.mode")!="subscribe" or
                not secrets.compare_digest(q.get("hub.verify_token","").encode(),VERIFY.encode())):
                raise HTTPException(403)
            return PlainTextResponse(q.get("hub.challenge",""))

        @app.post(PATH)
        async def inbound(request: Request):
            if not ready():
                raise HTTPException(503)
            raw = bytearray()
            async for chunk in request.stream():
                if len(raw)+len(chunk)>1048576:
                    raise HTTPException(413)
                raw.extend(chunk)
            sig = "sha256="+hmac.new(SECRET.encode(),raw,hashlib.sha256).hexdigest()
            if not secrets.compare_digest(sig.encode(),request.headers.get("x-hub-signature-256","").encode()):
                raise HTTPException(403)
            try:
                events = list(extract(json.loads(raw)))
            except (ValueError, TypeError, AttributeError, OverflowError):
                raise HTTPException(400)
            for row in events:
                self.sql("INSERT INTO wa_inbox(mid,number,stamp,body,state) VALUES(?,?,?,?,'new') ON CONFLICT(mid) DO NOTHING",row)
            return {"ok":True}
