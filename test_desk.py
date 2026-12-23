import os
import unittest
from datetime import date
from unittest.mock import Mock, patch

os.environ.update(DATABASE=":memory:", ENABLE_EVAL="1", TMS_API_KEY="", DEMO="0")
import app
import intent
import tms


class Workflow(unittest.TestCase):
    def setUp(self):
        app.db.execute("delete from chats")
        self.cid = app.start(
            dict(
                awb="A",
                brand="Test",
                ndr_id="N",
                reason_code="ADDRESS_ISSUE",
                customer={},
                address={"city": "Delhi"},
            ),
            "test",
        )["id"]
        self.clock = patch("agent.today", return_value=date(2026, 12, 21))
        self.clock.start()
        self.addCleanup(self.clock.stop)

    def send(self, s):
        return app.deliver(self.cid, s)

    def test_lost_response(self):
        requests = []

        def transport(args, **kw):
            requests.append(kw["input"])
            return Mock(returncode=28 if len(requests) == 1 else 0, stdout="{}\n200:")

        with patch("subprocess.run", transport), patch("time.sleep"):
            self.send("kal shaam")
            self.assertFalse(requests)
            self.send("haan")
            self.assertEqual(self.send("yes"), [])
        self.assertEqual(len(requests), 2)
        self.assertIn("Idempotency-Key", requests[0])
        self.assertEqual(requests[0], requests[1])

    def test_stop_failure(self):
        with patch("tms.request", side_effect=tms.Unavailable):
            self.assertEqual(self.send("STOP"), [])
        with patch("tms.request") as req:
            app.tick()
            self.assertEqual(self.send("hello"), [])
            self.assertEqual(req.call_count, 1)
            self.assertTrue(req.call_args.args[1].endswith("/opt-out"))

    def test_idle(self):
        with patch.object(app, "INTERVAL", 0):
            for _ in range(4):
                app.tick()
        c = app.load(self.cid)
        self.assertEqual(c["state"], "Human")
        self.assertEqual(sum(e["role"] == "Agent" for e in c["events"]), 2)

    def test_pincode(self):
        with patch(
            "tms.request",
            side_effect=[dict(serviceable=False), dict(serviceable=True), {}],
        ) as m:
            self.send("Flat 3, Street A, near Library, 999999")
            self.assertNotIn("pending", app.load(self.cid))
            self.send("110001")
            self.send("yes")
            self.assertEqual(
                m.call_args.args[2],
                dict(
                    line1="Flat 3, Street A",
                    landmark="Library",
                    pincode="110001",
                    city="Delhi",
                ),
            )

    def test_sunday_and_range(self):
        for s in ["sunday morning", "2026-12-25 afternoon", "2026-12-20 evening"]:
            self.send(s)
            self.assertNotIn("pending", app.load(self.cid))

    def test_paging(self):
        with patch(
            "tms.request",
            side_effect=[dict(data=[1], next_page=2), dict(data=[2], next_page=None)],
        ):
            self.assertEqual(list(tms.events("test")), [1, 2])

    def test_backoff(self):
        with (
            patch(
                "subprocess.run",
                side_effect=[
                    Mock(returncode=0, stdout="\n429:9"),
                    Mock(returncode=0, stdout="\n500:"),
                    Mock(returncode=0, stdout="{}\n200:"),
                ],
            ),
            patch("time.sleep") as sleep,
        ):
            tms.request("test", "ndr")
            self.assertEqual(sleep.call_args_list[0].args[0], 9)
            self.assertEqual(sleep.call_count, 2)

    def test_classifier(self):
        self.assertEqual(intent.predict("can i use my card please"), "pay")
        self.assertIsNone(intent.predict("Hi there!"))

    def test_negative(self):
        self.send("please cancel")
        self.send("no")
        self.assertFalse(app.load(self.cid).get("pending"))

    def test_human(self):
        with patch.object(app, "KEY", "test"):
            app.operate(self.cid, "take", app.Message(text="take"))
            self.assertFalse(self.send("tomorrow morning"))
            with self.assertRaises(app.HTTPException):
                app.operate(self.cid, "reply", app.Message(text="Free delivery"))


class Accounts(unittest.TestCase):
    def setUp(self):
        from fastapi.testclient import TestClient

        app.db.execute("DELETE FROM staff")
        app.sessions.clear()
        app.attempts.clear()
        token = patch.object(app, "OPS", "setup-test")
        token.start()
        self.addCleanup(token.stop)

        def client():
            return TestClient(app.app, base_url="https://testserver", headers={"X-Relay":"desk"})

        self.owner, self.worker, self.other = client(), client(), client()
        self.creds = dict(username="owner", password="sample-password")
        self.initial = dict(**self.creds, token="setup-test")

    def bootstrap(self):
        r = self.owner.post("/api/setup", json=self.initial)
        self.assertEqual(r.status_code, 200, r.text)
        self.assertEqual(r.json()["role"], "admin")
        for flag in ["Secure", "HttpOnly", "SameSite=strict"]:
            self.assertIn(flag,r.headers["set-cookie"])

    def test_setup_once(self):
        self.assertTrue(self.owner.get("/api/session").json()["setup"])
        self.assertEqual(self.owner.post("/api/setup", json=dict(self.initial,token="wrong")).status_code,403)
        self.bootstrap()
        self.assertFalse(self.worker.get("/api/session").json()["setup"])
        self.assertEqual(self.worker.post("/api/setup",json=self.initial).status_code,409)
        self.assertEqual(self.worker.get("/api/ops",headers={"X-Ops-Token":"setup-test"}).status_code,401)
        self.assertEqual(self.owner.post("/api/team/owner/disable").status_code,409)

    def test_permissions_and_revocation(self):
        self.bootstrap()
        creds=dict(self.creds,username="operator")
        self.assertEqual(self.owner.post("/api/team",json=dict(**creds,role="operator")).status_code,200)
        self.assertEqual(self.worker.post("/api/login",json=creds).status_code,200)
        self.assertEqual(self.worker.get("/api/ops").status_code,200)
        self.assertEqual(self.worker.get("/api/team").status_code,403)
        self.assertEqual(self.worker.post("/api/team",json=dict(**creds,role="admin")).status_code,403)
        self.assertEqual(self.worker.post("/api/team/owner/disable").status_code,403)
        self.assertEqual(self.owner.post("/api/team/operator/disable").status_code,200)
        self.assertEqual(self.worker.get("/api/ops").status_code,401)
        self.assertEqual(self.worker.post("/api/login",json=creds).status_code,401)
        self.assertEqual(self.owner.post("/api/team/operator/enable").status_code,200)
        self.assertEqual(self.worker.get("/api/ops").status_code,401)

    def test_session_lifecycle(self):
        self.bootstrap()
        self.other.post("/api/login",json=self.creds)
        r=self.owner.post("/api/password",json=dict(current=self.creds["password"],replacement="another-password"))
        self.assertEqual(r.status_code,200)
        self.assertEqual(self.other.get("/api/ops").status_code,401)
        self.assertEqual(self.other.post("/api/login",json=self.creds).status_code,401)
        self.assertEqual(self.owner.get("/api/ops").status_code,200)
        self.assertEqual(self.owner.post("/api/logout").status_code,200)
        self.assertEqual(self.owner.get("/api/ops").status_code,401)
        self.assertEqual(self.owner.post("/api/login",json=dict(self.creds,password="another-password")).status_code,200)
        for key,(name,_) in app.sessions.items():
            app.sessions[key]=(name,0)
        self.assertEqual(self.owner.get("/api/ops").status_code,401)

    def test_request_protection(self):
        self.owner.headers.clear()
        self.assertEqual(self.owner.post("/api/setup",json=self.initial).status_code,403)
        self.assertEqual(self.worker.post("/api/setup",json=self.initial,headers={"Sec-Fetch-Site":"cross-site"}).status_code,403)
        for _ in range(8):
            app.limit("owner")
        self.assertEqual(self.worker.post("/api/login",json=self.creds).status_code,429)


class Analytics(unittest.TestCase):
    def test_shipment_summary(self):
        record = dict(id="x", brand="Sample", awb="A", reason="ADDRESS", lang="en",
                      state="Resolved", created=100, ended=220, outcome="address",
                      events=[dict(role=r, text="private") for r in
                              ("Agent", "Customer", "Desk", "Event")])
        row = app.shipment_summary(record)
        self.assertTrue(row["rescued"])
        self.assertTrue(row["replied"])
        self.assertEqual(row["sent"], 2)
        self.assertNotIn("private", str(row))
        record.update(outcome="rto", events=[])
        row = app.shipment_summary(record)
        self.assertFalse(row["rescued"])
        self.assertFalse(row["replied"])
        self.assertEqual(row["sent"], 0)
