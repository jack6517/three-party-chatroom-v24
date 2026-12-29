"""V2.4.1 tests: no real accounts, tokens, chats or network."""
import re, json, hashlib, urllib.error, unittest
from unittest.mock import patch
from app import App
from core import send_host,read_data,stop_room,MailError
from dispatch import turn_key
from local_reply import instruction,ticket,parse_reply,commit_reply
from mailbox_api import GitHub
from test_v22 import Memory,ai
import test_v23_edge

class CASMemory(Memory):
    repo="test-owner/test-private-room"
    def verify(self):pass
    def reply_head(self):
        return hashlib.sha1(json.dumps(self.tree(),sort_keys=True).encode()).hexdigest()
    def create_reply_at_head(self,head,path,text,stopped):
        if self.reply_head()!=head or stopped() or "STOP" in self.files or path in self.files:raise MailError("conflict")
        self.put(path,text)

def full(packet,body="实际回复"):
    t=re.search(r"\nXC_REPLY ([0-9a-f]{32})\n",packet)[1]
    return f"XC_REPLY {t}\n\n{body}\n\nXC_END {t}"

class PacketTests(unittest.TestCase):
    def setUp(self):
        self.repo=CASMemory();self.secret=b"test-secret"
        self.s=send_host(self.repo,"测试用户发言","GPT")[0];self.k=turn_key(self.s)
    def pack(self):return instruction(self.s,self.k,self.secret)
    def test_two_rounds_no_model_tools(self):
        for n in range(2):
            if n:
                self.s=send_host(self.repo,"继续")[0];self.k=turn_key(self.s)
                self.assertIn("GPT回答",self.pack())
            text=self.pack();self.assertIn("无需读取或写入 GitHub",text)
            self.assertNotIn(self.repo.repo,text)
            commit_reply(self.repo,self.k,full(text,"GPT回答"),self.secret,lambda:False)
            self.s=read_data(self.repo)[0];self.k=turn_key(self.s)
            self.assertEqual(self.k[2],"DSH")
            self.assertIn("GPT回答",self.pack())
            commit_reply(self.repo,self.k,full(self.pack(),"DSH回应"),self.secret,lambda:False)
            self.assertEqual(read_data(self.repo)[0]["phase"],"waiting_host")
        self.assertEqual(len([p for p in self.repo.tree() if p.startswith("to_")]),4)
    def test_reverse_order_and_prior(self):
        stop_room(self.repo)
        self.s=send_host(self.repo,"换话题","DSH")[0];self.k=turn_key(self.s)
        self.assertNotIn("测试用户发言",self.pack())
        commit_reply(self.repo,self.k,full(self.pack(),"雪"),self.secret,lambda:False)
        self.s=read_data(self.repo)[0];self.k=turn_key(self.s)
        self.assertIn("雪",self.pack())
        self.assertEqual(self.k[2],"GPT")
    def test_duplicate_and_stale_marker(self):
        old=full(self.pack());commit_reply(self.repo,self.k,old,self.secret,lambda:False)
        with self.assertRaises(MailError):commit_reply(self.repo,self.k,old,self.secret,lambda:False)
        self.s=read_data(self.repo)[0];self.k=turn_key(self.s)
        with self.assertRaises(MailError):commit_reply(self.repo,self.k,old,self.secret,lambda:False)
    def test_stop(self):
        old=full(self.pack());stop_room(self.repo)
        with self.assertRaises(MailError):commit_reply(self.repo,self.k,old,self.secret,lambda:False)
        self.assertFalse(any(p.startswith("to_") for p in self.repo.tree()))
    def test_host_edit_invalidates_ticket(self):
        old=full(self.pack());path=next(p for p in self.repo.tree() if p.startswith("from_host/"))
        f=self.repo.get(path);self.repo.put(path,f["text"].replace("测试用户发言","修改后的发言"),f["sha"])
        with self.assertRaises(MailError):commit_reply(self.repo,self.k,old,self.secret,lambda:False)
    def test_conflict_at_commit(self):
        old=full(self.pack())
        real=self.repo.create_reply_at_head
        def race(*args):
            self.repo.put("STOP","stop")
            return real(*args)
        self.repo.create_reply_at_head=race
        with self.assertRaises(MailError):commit_reply(self.repo,self.k,old,self.secret,lambda:False)
        self.assertFalse(any(p.startswith("to_") for p in self.repo.tree()))
    def test_local_stop_latch(self):
        with self.assertRaises(MailError):commit_reply(self.repo,self.k,full(self.pack()),self.secret,lambda:True)
    def test_bad_envelopes(self):
        t=ticket(self.s,self.k,self.secret)
        for x in ("no marker",f"XC_REPLY {t}\n\nXC_END {t}",full(self.pack(),"a\nXC_END "+t+"\nb"),full(self.pack(),"x"*50000)):
            with self.assertRaises(MailError):parse_reply(x,t)
    def test_secret_restart_invalidates_ticket(self):
        with self.assertRaises(MailError):parse_reply(full(self.pack()),ticket(self.s,self.k,b"new"))
    def test_only_current_and_previous_round_no_shared_or_old_private(self):
        self.repo.put("shared/files/private-note.txt","secret note")
        self.repo.put("private/note.md","hidden data")
        self.assertNotIn("secret note",self.pack());self.assertNotIn("hidden data",self.pack())

class HTTPReturnTests(unittest.TestCase):
    def setUp(self):
        self.f=test_v23_edge.EdgeIntegration();self.f.setUp();self.addCleanup(self.f.tearDown)
        self.f.a.api=CASMemory()
    def test_manual_both_no_extension(self):
        f=self.f;s=f.post("send",{"body":"你好","first":"DSH"})
        for role in ("DSH","GPT"):
            self.assertTrue(s["reply_available"]);self.assertEqual(s["expected"],role)
            s=f.post("local-reply",{"slot_id":s["slot_id"],"confirmed":True,"text":full(s["manual_instruction"],role+"实际回复")})
        self.assertEqual(s["phase"],"waiting_host");self.assertEqual(s["round"]["replies"],2)
    def test_edge_roundtrip_and_manual_other(self):
        f=self.f;f.pair();s=f.post("send",{"body":"自动","first":"GPT"});job=f.claim()
        self.assertIn("本地代写模式",job["instruction"])
        self.assertTrue(f.edge("permit",{"nonce":job["nonce"]})["permit"])
        self.assertTrue(f.edge("finish",{"nonce":job["nonce"],"result":"sent"})["ok"])
        f.wait_finished()
        self.assertTrue(f.edge("receipt",{"nonce":job["nonce"]})["permit"])
        with self.assertRaises(urllib.error.HTTPError):f.edge("reply",{"nonce":"wrong","text":full(job["instruction"])})
        with self.assertRaises(urllib.error.HTTPError):f.edge("reply",{"nonce":job["nonce"],"text":full(job["instruction"])},origin="chrome-extension://"+'b'*32)
        self.assertTrue(f.edge("reply",{"nonce":job["nonce"],"text":full(job["instruction"],"真实GPT回复")})["ok"])
        with self.assertRaises(urllib.error.HTTPError):f.edge("reply",{"nonce":job["nonce"],"text":full(job["instruction"])})
        s=f.refresh();self.assertEqual(s["expected"],"DSH");self.assertIn("真实GPT回复",s["manual_instruction"])
        s=f.post("local-reply",{"slot_id":s["slot_id"],"confirmed":True,"text":full(s["manual_instruction"])})
        self.assertEqual(s["phase"],"waiting_host")
    def test_edge_stop_revokes_capture(self):
        f=self.f;f.pair();s=f.post("send",{"body":"停止测试","first":"GPT"});j=f.claim()
        self.assertTrue(f.edge("permit",{"nonce":j["nonce"]})["permit"])
        self.assertTrue(f.edge("finish",{"nonce":j["nonce"],"result":"sent"})["ok"]);f.wait_finished()
        f.post("stop",{})
        self.assertFalse(f.edge("receipt",{"nonce":j["nonce"]})["permit"])
        with self.assertRaises(urllib.error.HTTPError):f.edge("reply",{"nonce":j["nonce"],"text":full(j["instruction"])})
    def test_unconfirmed_or_wrong_slot(self):
        f=self.f;s=f.post("send",{"body":"你好","first":"GPT"})
        for slot,confirm in [(s["slot_id"],False),(["wrong",1,"GPT"],True)]:
            with self.assertRaises(urllib.error.HTTPError):f.post("local-reply",{"slot_id":slot,"confirmed":confirm,"text":full(s["manual_instruction"])})
    def test_direct_mode_explicit_only(self):
        f=self.f
        with self.assertRaises(urllib.error.HTTPError):f.post("mode",{"direct":True})
        self.assertTrue(f.post("mode",{"direct":True,"confirmed":True})["direct_mailbox"])
        s=f.post("send",{"body":"直连测试","first":"GPT"})
        self.assertIn("CHATROOM_V22.md",s["manual_instruction"]);self.assertFalse(s["reply_available"])
        with self.assertRaises(urllib.error.HTTPError):f.post("mode",{"direct":False})

class RESTCommitTests(unittest.TestCase):
    def test_nonforce_ref_and_stop_race(self):
        repo=GitHub("test-only","test-owner/test-room")
        h,b,t,c,x="a"*40,"b"*40,"c"*40,"d"*40,"e"*40
        path="to_dsh/0001_2026-01-01_回复.md"
        calls=[]
        def fake(method,p,payload=None,missing=False):
            calls.append((method,p,payload))
            if p=="git/ref/heads/main":return {"ref":"refs/heads/main","object":{"sha":h}}
            if p=="git/commits/"+h:return {"tree":{"sha":b}}
            if p=="git/trees/"+b+"?recursive=1":return {"tree":[],"truncated":False}
            if p=="git/blobs":return {"sha":x}
            if p=="git/trees":return {"sha":t}
            if p=="git/commits":return {"sha":c}
            if p=="git/refs/heads/main":return {"object":{"sha":c}}
            raise AssertionError(p)
        with patch.object(repo,"call",side_effect=fake):
            repo.create_reply_at_head(h,path,"reply",lambda:False)
        self.assertEqual(calls[-1],("PATCH","git/refs/heads/main",{"sha":c,"force":False}))
        self.assertTrue(any(v and v.get("parents")==[h] for _,_,v in calls))
        calls.clear()
        with patch.object(repo,"call",side_effect=fake):
            with self.assertRaises(MailError):repo.create_reply_at_head(h,path,"reply",lambda:len(calls)>3)
        self.assertFalse(any(m=="PATCH" for m,_,_ in calls))

if __name__=="__main__":unittest.main()
