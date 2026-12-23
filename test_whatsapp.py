import hashlib
import hmac
import json
import os
import time
import unittest
from unittest.mock import patch
from fastapi.testclient import TestClient

os.environ.update(DATABASE=":memory:", ENABLE_EVAL="1", TMS_API_KEY="", DEMO="0")
import app
import whatsapp as wa


class ChannelTests(unittest.TestCase):
    def setUp(self):
        for table in ("wa_links","wa_inbox","wa_out","chats"):
            app.db.execute("DELETE FROM "+table)
        app.keys[app.digest("")]=""
        self.cid=app.start(dict(awb="T1",ndr_id="x",reason_code="ADDRESS_ISSUE",
                                customer={},brand="Demo",address={"city":"Delhi"}),"")["id"]
        config=patch.multiple(wa,SECRET="local",TOKEN="test",PHONE="123456",VERIFY="verify",
                              VERSION="v23.0",ENABLED=True)
        config.start()
        self.addCleanup(config.stop)
        sender=patch.object(wa,"post_text",side_effect=["w1","w2","w3","w4"])
        self.send=sender.start()
        self.addCleanup(sender.stop)
        self.client=TestClient(app.app,base_url="https://testserver")
        self.number="15550101010"

    def push(self,text="hello",mid="in1",sender=None,phone="123456",status=None):
        msg={"id":mid,"from":sender or self.number,"type":"text",
             "timestamp":str(int(time.time())),"text":{"body":text}}
        value={"metadata":{"phone_number_id":phone},"messages":[msg]}
        if status:
            value.pop("messages")
            value["statuses"]=[{"id":"w1","status":status}]
        data={"object":"whatsapp_business_account","entry":[{"changes":[{"field":"messages","value":value}]}]}
        raw=json.dumps(data).encode()
        sig=hmac.new(b"local",raw,hashlib.sha256).hexdigest()
        result=self.client.post(wa.PATH,content=raw,headers={"X-Hub-Signature-256":"sha256="+sig})
        self.assertEqual(result.status_code,200)
        return app.wa.process()

    def pair(self):
        code=app.wa.pair(self.cid,self.number)["code"]
        self.push(code,"first")
        self.assertEqual(self.send.call_count,1)

    def test_webhook_verification(self):
        self.assertEqual(self.client.get(wa.PATH).status_code,403)
        q={"hub.mode":"subscribe","hub.verify_token":"verify","hub.challenge":"443"}
        self.assertEqual(self.client.get(wa.PATH,params=q).text,"443")
        self.assertEqual(self.client.post(wa.PATH,json={}).status_code,403)
        self.assertFalse(self.push(phone="987654"))
        with patch.object(wa,"ENABLED",False):
            self.assertEqual(self.client.post(wa.PATH,json={}).status_code,503)

    def test_binding_and_replay(self):
        code=app.wa.pair(self.cid,self.number)["code"]
        self.push(code,"wrong",sender="15550101011")
        self.push("JOIN 1234567890123456","bad")
        self.send.assert_not_called()
        self.push(code)
        self.assertFalse(self.push(code))
        self.push("tomorrow morning","second")
        self.assertFalse(self.push("tomorrow morning","second"))
        self.assertEqual(self.send.call_count,2)
        self.assertEqual(self.client.get("/api/chat/"+self.cid).status_code,409)
        self.assertNotIn(self.number,str(app.desk()))
        self.assertFalse(app.wa.sql("SELECT mid FROM wa_inbox WHERE body IS NOT NULL"))

    def test_opt_out_and_expiry(self):
        self.pair()
        app.wa.sql("UPDATE wa_links SET last_at=1")
        with self.assertRaises(app.HTTPException):
            app.wa.send(app.load(self.cid),"test")
        self.push("STOP")
        self.assertIsNone(app.wa.link(self.cid))
        self.assertEqual(app.load(self.cid)["state"],"Stopped")
        self.assertEqual(self.send.call_count,1)

    def test_staff_routing_and_status(self):
        self.pair()
        self.push(status="delivered")
        self.assertIn("WhatsApp · delivered",str(app.load(self.cid)["events"]))
        body=app.Message(text="I can check that.")
        app.operate(self.cid,"take",body)
        self.push("hello","second")
        self.assertEqual(self.send.call_count,1)
        with self.assertRaises(app.HTTPException):
            app.operate(self.cid,"reply",body)
        app.operate(self.cid,"whatsapp",body)
        self.send.assert_called_with(self.number,body.text)
        app.wa.disconnect(self.cid)
        self.assertEqual(self.client.get("/api/chat/"+self.cid).status_code,409)

    def test_pairing_permissions(self):
        path="/api/whatsapp/"+self.cid+"/pair"
        options=dict(json={"phone":self.number},headers={"X-Relay":"desk"})
        self.assertEqual(self.client.post(path,**options).status_code,401)
        app.app.dependency_overrides[app.auth]=lambda: {"role":"operator"}
        self.addCleanup(app.app.dependency_overrides.clear)
        self.assertEqual(self.client.post(path,**options).status_code,403)

    def test_expired_code(self):
        code=app.wa.pair(self.cid,self.number)["code"]
        app.wa.sql("UPDATE wa_links SET expires=0")
        self.push(code)
        self.assertIsNone(app.wa.link(self.cid))
        self.send.assert_not_called()
