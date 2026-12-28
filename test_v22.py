"""Regression tests for V2.2; all repository/Windows automation I/O mocked."""
import unittest, hashlib, json, threading, urllib.request, urllib.error, http.cookiejar, tempfile, pathlib, time
from unittest.mock import patch
from core import *
from dispatch import TurnDispatch,turn_key,turn_instruction
from app import App, serve, BINDING_FIELDS

class Memory:
    def __init__(self):self.files={};self.fail=None
    def tree(self):return {p:r["sha"] for p,r in self.files.items()}
    def get(self,p,missing=False):
        if p not in self.files:
            if missing:return None
            raise MailError("missing")
        return self.files[p].copy()
    def cached(self,p,sha):
        r=self.get(p);assert r["sha"]==sha;return r["text"]
    def put(self,p,t,sha=None):
        if self.fail==p:raise MailError("simulated failure")
        old=self.files.get(p)
        if (old and old["sha"]!=sha) or (not old and sha):raise MailError("conflict")
        self.files[p]={"text":t,"sha":hashlib.sha1(t.encode()).hexdigest()}
    def delete(self,p,sha):
        if self.get(p)["sha"]!=sha:raise MailError("conflict")
        del self.files[p]

def ai(a,s,who,turn,seen,nex,status="reply"):
    folder="to_dsh" if who=="GPT" else "to_gpt"
    seq=max([int(p.split("/")[1].split("_")[0]) for p in a.tree() if p.startswith(folder+"/") and MSG_RE.fullmatch(p)],default=0)+1
    a.put(f"{folder}/{seq:04d}_2026-12-27_测试.md",f"---\nsession_id: {s['session']['session_id']}\ntimestamp: {now().isoformat()}\nturn: {turn}\nseen_host_seq: {seen}\nnext: {nex}\nstatus: {status}\n---\n\n测试第{turn}条")
def state(a):return read_data(a)[0]
def bindings():return {who:{field:who+"-"+field for field in BINDING_FIELDS} for who in PEOPLE}
class Clock:
    def __init__(self):self.t=0
    def __call__(self):return self.t

class CoreTests(unittest.TestCase):
    def setUp(self):self.a=Memory()
    def start(self,first="DSH"):return send_host(self.a,"用户的想法",first)[0]
    def test_idle(self):self.assertEqual(state(self.a)["phase"],"idle")
    def test_host_creates_v3_and_first_slot(self):
        s=self.start();self.assertEqual(s["session"]["version"],3);self.assertEqual(s["session"]["turn_policy"],"host_rounds")
        self.assertEqual(s["round"]["replies"],0);self.assertEqual(s["expected"],"DSH");self.assertEqual(s["messages"][0]["speaker"],"用户");self.assertNotIn("STOP",self.a.files)
    def test_first_may_return_host_but_second_still_replies(self):
        s=self.start();ai(self.a,s,"DSH",1,1,"host","end");s=state(self.a)
        self.assertEqual(s["expected"],"GPT");self.assertTrue(s["round"]["policy_note"]);self.assertEqual(s["round"]["replies"],1)
    def test_second_may_request_more_but_host_owns_gate(self):
        s=self.start();ai(self.a,s,"DSH",1,1,"GPT");ai(self.a,s,"GPT",2,1,"DSH");s=state(self.a)
        self.assertEqual(s["phase"],"waiting_host");self.assertIsNone(s["expected"]);self.assertEqual(s["round"]["replies"],2);self.assertTrue(s["round"]["policy_note"]);self.assertIsNone(turn_key(s))
    def test_continue_creates_next_round_same_topic(self):
        s=self.start();ai(self.a,s,"DSH",1,1,"GPT");ai(self.a,s,"GPT",2,1,"host")
        n,new,_=send_host(self.a,"继续");self.assertFalse(new);self.assertEqual(n["session"]["session_id"],s["session"]["session_id"])
        self.assertEqual(n["round"]["index"],2);self.assertEqual(n["round"]["replies"],0);self.assertEqual(turn_key(n)[1:],(3,"DSH"))
        ai(self.a,n,"DSH",3,2,"GPT");ai(self.a,n,"GPT",4,2,"host");self.assertEqual(state(self.a)["phase"],"waiting_host")
    def test_no_consecutive_autonomous_replies(self):
        s=self.start();ai(self.a,s,"DSH",1,1,"GPT");ai(self.a,s,"GPT",2,1,"DSH");ai(self.a,s,"DSH",3,1,"GPT")
        self.assertEqual(state(self.a)["phase"],"conflict");self.assertIsNone(turn_key(state(self.a)))
    def test_no_host_send_until_two_replies(self):
        s=self.start();self.assertRaises(MailError,send_host,self.a,"第二句")
        ai(self.a,s,"DSH",1,1,"GPT");self.assertRaises(MailError,send_host,self.a,"第二句")
        self.assertEqual(len([p for p in self.a.files if p.startswith("from_host/")]),1)
        ai(self.a,s,"GPT",2,1,"host");self.assertEqual(send_host(self.a,"补充")[0]["round"]["index"],2)
    def test_external_host_bypass_fails_closed(self):
        s=self.start();write_host(self.a,self.a.tree(),s["session"]["session_id"],"不该开始")
        self.assertEqual(state(self.a)["phase"],"conflict")
    def test_wrong_role_or_host_seq_fails_closed(self):
        s=self.start();ai(self.a,s,"GPT",1,1,"DSH");self.assertEqual(state(self.a)["phase"],"conflict")
    def test_second_wrong_host_seq_fails_closed(self):
        s=self.start();ai(self.a,s,"DSH",1,1,"GPT");ai(self.a,s,"GPT",2,2,"host");self.assertEqual(state(self.a)["phase"],"conflict")
    def test_duplicate_turn_fails_closed(self):
        s=self.start();ai(self.a,s,"DSH",1,1,"GPT");ai(self.a,s,"DSH",1,1,"GPT");self.assertEqual(state(self.a)["phase"],"conflict")
    def test_reverse_first_order(self):
        s=self.start("GPT");self.assertEqual(s["expected"],"GPT");ai(self.a,s,"GPT",1,1,"DSH");self.assertEqual(state(self.a)["expected"],"DSH")
        ai(self.a,s,"DSH",2,1,"host");self.assertEqual(state(self.a)["phase"],"waiting_host")
    def test_no_arbitrary_old_turn_limit(self):
        s=self.start()
        for n in range(1,23):
            if n>1:s=send_host(self.a,"继续")[0]
            ai(self.a,s,"DSH",2*n-1,n,"GPT");ai(self.a,s,"GPT",2*n,n,"host")
            self.assertEqual(state(self.a)["phase"],"waiting_host")
        self.assertEqual(state(self.a)["round"]["index"],22)
    def test_stop_midround_and_fresh_topic(self):
        s=self.start();ai(self.a,s,"DSH",1,1,"GPT");self.assertEqual(stop_room(self.a)["phase"],"stopped")
        n,new,_=send_host(self.a,"重新聊");self.assertTrue(new);self.assertNotEqual(n["session"]["session_id"],s["session"]["session_id"]);self.assertEqual(n["round"]["index"],1)
        self.assertEqual(n["round"]["host_seq"],2);self.assertEqual(turn_key(n)[1],1)
    def test_failed_start_preserves_stop(self):
        self.a.fail="SESSION.json";self.assertRaises(MailError,send_host,self.a,"测试");self.assertIn("STOP",self.a.files)
    def test_v2_history_requires_stop(self):
        self.a.put("SESSION.json",json.dumps(dict(version=2,session_id="old",first_speaker="DSH",max_ai_messages=8)))
        write_host(self.a,self.a.tree(),"old","旧话");s=state(self.a)
        self.assertTrue(s["upgrade_required"]);self.assertIsNone(turn_key(s));self.assertRaises(MailError,send_host,self.a,"新")
        stop_room(self.a);n,_,_=send_host(self.a,"新");self.assertEqual(n["session"]["version"],3);self.assertEqual(len(n["messages"]),2)
    def test_v1_still_readable(self):
        self.a.put("SESSION.json",json.dumps(dict(version=1,session_id="old",first_speaker="DSH",max_ai_messages=4)))
        self.assertEqual(state(self.a)["phase"],"legacy");self.assertRaises(MailError,send_host,self.a,"新")
    def test_task_revision(self):
        s=create_task(self.a,"设计","说明","GPT");t=s["tasks"][0];s=update_task(self.a,t["id"],"进行中","",t["sha"])
        self.assertEqual(s["tasks"][0]["status"],"进行中");self.assertRaises(MailError,update_task,self.a,t["id"],"已完成","",t["sha"])
    def test_file_name_validation(self):
        self.assertTrue(valid_name("设计稿.png"));self.assertFalse(valid_name("../私密.md"))

class DispatchTests(unittest.TestCase):
    def setUp(self):
        self.a=Memory();self.clock=Clock();self.d=TurnDispatch(clock=self.clock)
    def start(self,arm=True):
        s=send_host(self.a,"第一句")[0]
        if arm:self.d.arm(s["session"]["session_id"])
        return s
    def step(self):return self.d.decide(state(self.a),True,True)
    def test_not_armed_no_wakeup(self):
        self.start(False);self.assertIsNone(self.step())
    def test_two_dispatches_and_wait_then_continue(self):
        s=self.start();k=self.step();self.assertEqual(k[1:],(1,"DSH"));self.d.finish(k,"sent");self.assertIsNone(self.step())
        ai(self.a,s,"DSH",1,1,"GPT");k=self.step();self.assertEqual(k[1:],(2,"GPT"));self.d.finish(k,"sent")
        ai(self.a,s,"GPT",2,1,"DSH") # deliberately asks for another turn; owner must gate it
        for _ in range(20):
            self.clock.t+=5;self.assertIsNone(self.step())
        s=send_host(self.a,"继续")[0];k=self.step();self.assertEqual(k[1:],(3,"DSH"))
    def test_timeout_no_resend(self):
        self.start();k=self.step();self.d.finish(k,"sent");self.clock.t=61;self.assertIsNone(self.step());self.assertTrue(self.d.can_retry(state(self.a)))
    def test_preflight_retry_bounded(self):
        self.start();k=self.step();self.d.finish(k,"busy");self.assertIsNone(self.step());self.clock.t=4;self.assertEqual(self.step(),k);self.d.finish(k,"busy");self.clock.t=31;self.assertIsNone(self.step())
    def test_uncertain_not_repeated_and_explicit_retry(self):
        s=self.start();k=self.step();self.d.finish(k,"uncertain");self.clock.t=75;self.assertIsNone(self.step());self.d.retry(s);self.assertEqual(self.step(),k)
    def test_restart_persisted_attempt_blocks(self):
        s=self.start();k=self.step();self.d.mark_attempt(k);other=TurnDispatch(clock=self.clock,known=self.d.known);other.arm(s["session"]["session_id"])
        self.assertIsNone(other.decide(s,True,True))
    def test_stop_prevents_second(self):
        s=self.start();k=self.step();self.d.finish(k,"sent");ai(self.a,s,"DSH",1,1,"GPT");stop_room(self.a);self.assertIsNone(self.step());self.assertIsNone(self.d.armed)
    def test_instruction_explicit_role_and_owner_seq(self):
        s=self.start();k=self.step();i=turn_instruction(s,k)
        self.assertIn("第 1/2 条",i);self.assertIn("seen_host_seq=1",i);self.assertIn("next=GPT",i);self.assertIn("CHATROOM_V22.md",i)
        ai(self.a,s,"DSH",1,1,"GPT");s=state(self.a);i=turn_instruction(s,turn_key(s));self.assertIn("第 2/2 条",i);self.assertIn("next=host",i);self.assertIn("等待",i)

class AppTests(unittest.TestCase):
    def make_app(self,config=None):
        a=App(config_path=config);a.api=Memory();a.open=True;a.auto=True;a.bindings=bindings();return a
    def test_guard(self):
        a=self.make_app();s=send_host(a.api,"测试")[0];a.dispatcher.arm(s["session"]["session_id"]);k=a.dispatcher.decide(s,True,True);seen=[]
        def bridge(b,mode,instruction,guard):
            self.assertTrue(pathlib.Path(guard).is_file());self.assertEqual(b,a.bindings["DSH"]);self.assertIn("turn=1",instruction)
            seen.append(guard);return {"kind":"sent"}
        a.bridge=bridge;a.dispatch(k);self.assertEqual(len(seen),1);self.assertFalse(pathlib.Path(seen[0]).exists())
    def test_stop_before_bridge(self):
        a=self.make_app();s=send_host(a.api,"测试")[0];a.dispatcher.arm(s["session"]["session_id"]);k=a.dispatcher.decide(s,True,True);stop_room(a.api)
        with patch.object(a,"bridge") as mock:a.dispatch(k);mock.assert_not_called()
    def test_cancel_revokes_permit(self):
        a=self.make_app();s=send_host(a.api,"测试")[0];a.dispatcher.arm(s["session"]["session_id"]);k=a.dispatcher.decide(s,True,True)
        def bridge(b,mode,instruction,guard):
            a.cancel_dispatch();self.assertFalse(pathlib.Path(guard).exists());return {"kind":"canceled"}
        a.bridge=bridge;a.dispatch(k);self.assertTrue(a.cancel.is_set())
    def test_settings_restore_without_token(self):
        with tempfile.TemporaryDirectory() as d:
            path=pathlib.Path(d)/"settings.json";a=self.make_app(path);a.credential_target="test_target"
            s=send_host(a.api,"测试")[0];k=turn_key(s);a.dispatcher.mark_attempt(k);a.save_settings()
            cfg=json.loads(path.read_text());self.assertNotIn("token",cfg);restored=App(config_path=path)
            self.assertTrue(restored.auto);self.assertEqual(restored.credential_target,"test_target");self.assertIn(k,restored.dispatcher.known);self.assertIsNone(restored.dispatcher.armed)
    def test_manual_instruction_only_current_slot(self):
        a=self.make_app();a.auto=False;s=send_host(a.api,"测试")[0];v=a.state()["manual_instruction"];self.assertIn("DSH 回复本回合第 1/2 条",v)
        ai(a.api,s,"DSH",1,1,"GPT");self.assertIn("GPT 回复本回合第 2/2 条",a.state()["manual_instruction"])
        ai(a.api,s,"GPT",2,1,"host");self.assertEqual(a.state()["manual_instruction"],"")
    def test_http_full_pair_and_continue(self):
        server,a,url=serve(False);a.api=Memory();a.open=True;a.auto=True;a.bindings=bindings();calls=[]
        a.bridge=lambda b,mode,instruction,guard:(calls.append(instruction) or {"kind":"sent"})
        threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            base=url.split("/?")[0];op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()));op.open(url).read()
            def post(path,data):
                q=urllib.request.Request(base+"/api/"+path,data=json.dumps(data).encode(),headers={"Content-Type":"application/json","Origin":base},method="POST");return json.load(op.open(q))
            def get():return json.load(op.open(base+"/api/state"))
            def wait(n):
                for _ in range(100):
                    if len(calls)==n and a.dispatcher.active is None:return
                    time.sleep(.01)
                self.fail("missing dispatch")
            s=post("send",{"body":"第一句"});wait(1)
            with self.assertRaises(urllib.error.HTTPError):post("send",{"body":"不该提前发"})
            ai(a.api,s,"DSH",1,1,"host");get();wait(2)
            ai(a.api,s,"GPT",2,1,"DSH");s2=get();self.assertEqual(s2["phase"],"waiting_host")
            for _ in range(4):get()
            self.assertEqual(len(calls),2)
            continued=post("send",{"body":"继续"});wait(3);self.assertEqual(continued["round"]["index"],2)
            self.assertIn("turn=3",calls[-1]);post("stop",{});get();self.assertEqual(len(calls),3)
        finally:server.shutdown();server.server_close()
    def test_http_preview_and_auth(self):
        server,a,url=serve(True);threading.Thread(target=server.serve_forever,daemon=True).start()
        try:
            base=url.split("/?")[0];op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
            with self.assertRaises(urllib.error.HTTPError):urllib.request.urlopen(base+"/api/state")
            self.assertIn(b"<!doctype html>",op.open(url).read());self.assertTrue(json.load(op.open(base+"/api/state"))["preview"])
            req=urllib.request.Request(base+"/api/send",data=b'{"body":"no"}',headers={"Content-Type":"application/json","Origin":base},method="POST")
            with self.assertRaises(urllib.error.HTTPError):op.open(req)
        finally:server.shutdown();server.server_close()

if __name__=="__main__":unittest.main(verbosity=2)
