"""Offline checks of the new per-slot fallback, duration and diagnostic protocol."""
import pathlib, tempfile, unittest, urllib.error
from app import App
from dispatch import TurnDispatch, turn_key, turn_instruction
from test_v22 import Memory, ai, state
from core import send_host
from browser_relay import BrowserRelay
import test_v23_edge

class V24Tests(unittest.TestCase):
    def setUp(self):
        self.f=test_v23_edge.EdgeIntegration()
        self.f.setUp()
        self.addCleanup(self.f.tearDown)
        self.f.pair()

    def test_manual_fallback_preserves_pairing_and_auto_next_turn(self):
        f=self.f
        # A disconnected relay has not sent the instruction.
        f.a.edge_last=0
        s=f.post('send',{'body':'第一轮','first':'GPT'})
        self.assertTrue(s['manual_switch_available'])
        self.assertIn('未保持连接',s['bridge_status']['GPT'])
        self.assertFalse(s['manual_instruction'])
        s=f.post('manual-slot',{'confirmed':True,'slot_id':s['slot_id']})
        self.assertTrue(s['edge_paired'])
        self.assertFalse(s['auto'])
        self.assertIn('GPT 回复本回合第 1/2 条',s['manual_instruction'])
        self.assertIsNone(f.a.edge.job)
        f.a.edge_last=__import__('time').monotonic()
        self.assertFalse(f.refresh()['dispatching'])
        ai(f.a.api,s,'GPT',1,1,'DSH')
        s=f.refresh()
        self.assertIn('DSH 回复',s['manual_instruction'])
        ai(f.a.api,s,'DSH',2,1,'host')
        self.assertEqual(f.refresh()['phase'],'waiting_host')
        s=f.post('send',{'body':'第二轮'})
        j=f.claim()
        self.assertTrue(s['auto'])
        self.assertIn('turn=3',j['instruction'])
        self.assertTrue(f.edge('permit',{'nonce':j['nonce']})['permit'])
        self.assertTrue(f.edge('finish',{'nonce':j['nonce'],'result':'sent'})['ok'])

    def test_no_switch_during_active_or_for_wrong_slot(self):
        f=self.f
        s=f.post('send',{'body':'测试','first':'GPT'});j=f.claim()
        with self.assertRaises(urllib.error.HTTPError):
            f.post('manual-slot',{'confirmed':True,'slot_id':s['slot_id']})
        self.assertTrue(f.edge('finish',{'nonce':j['nonce'],'result':'busy','reason':'DRAFT'})['ok'])
        f.wait_finished()
        with self.assertRaises(urllib.error.HTTPError):
            f.post('manual-slot',{'confirmed':True,'slot_id':[s['slot_id'][0],999,'GPT']})
        s=f.refresh()
        self.assertTrue(s['manual_switch_available'])
        self.assertIn('未发送草稿',s['bridge_status']['GPT'])

    def test_unconfirmed_switch_rejected(self):
        f=self.f;f.a.edge_last=0
        s=f.post('send',{'body':'测试','first':'GPT'})
        with self.assertRaises(urllib.error.HTTPError):
            f.post('manual-slot',{'confirmed':False,'slot_id':s['slot_id']})

class UnitTests(unittest.TestCase):
    def test_short_prompt_keeps_authorization(self):
        a=Memory();s=send_host(a,'短指令')[0];k=turn_key(s);p=turn_instruction(s,k)
        self.assertLess(len(p),310)
        for x in ('CHATROOM_V22.md','SESSION.json','STOP','当前原会话','seen_host_seq=1','turn=1','next=GPT','只追加一条','不后台'):
            self.assertIn(x,p)
    def test_persist_manual_slot(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'config.json';a=App(config_path=p)
            a.api=Memory();s=send_host(a.api,'测试')[0];key=turn_key(s)
            a.dispatcher.switch_manual(s);a.save_settings()
            b=App(config_path=p)
            self.assertIn(key,b.dispatcher.manual);self.assertFalse(b.auto_for(key[2],key))
    def test_expiration_reason_and_timeout_reason(self):
        t=[0];a=Memory();s=send_host(a,'测试')[0];d=TurnDispatch(clock=lambda:t[0])
        d.arm(s['session']['session_id']);key=d.decide(s,True,True)
        d.finish(key,'busy','原会话有未发送草稿');t[0]=31
        self.assertIsNone(d.decide(s,True,True))
        self.assertIn('未发送草稿',d.status[key[2]])
        self.assertTrue(d.can_switch_manual(s))
        r=BrowserRelay(clock=lambda:t[0]);url='https://chatgpt.com/c/test'
        self.assertTrue(r.pair(r.token,'1234567890abcdef',url))
        n=r.submit(key,'测试');t[0]=62
        self.assertEqual(r.take_result_info(n),('busy','RELAY_OFFLINE'))
    def test_relay_reason_whitelist(self):
        r=BrowserRelay();url='https://chatgpt.com/c/test';owner='1234567890abcdef'
        r.pair(r.token,owner,url);n=r.submit(('x',1,'GPT'),'测试');r.claim(r.token,owner,url)
        self.assertTrue(r.finish(r.token,owner,url,n,'busy','arbitrary text'))
        self.assertEqual(r.take_result_info(n),('busy',''))
if __name__=='__main__':unittest.main()
