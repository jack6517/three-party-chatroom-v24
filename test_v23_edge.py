import unittest, json, time, threading, urllib.request, urllib.error, http.cookiejar
from test_v22 import Memory, ai
from app import serve, valid_binding

class EdgeIntegration(unittest.TestCase):
    def setUp(self):
        self.server,self.a,url=serve(False)
        self.a.api=Memory();self.a.open=True
        self.thread=threading.Thread(target=self.server.serve_forever,daemon=True);self.thread.start()
        self.base=url.split('/?')[0]; self.op=urllib.request.build_opener(urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar()))
        self.op.open(url).read()
        self.origin='chrome-extension://'+'a'*32
        self.owner='browser-connection-123456'
        self.url='https://chatgpt.com/c/real-original-test'
        self.code=self.post('edge-code',{})['code']
        self.secret=self.code.split(':',1)[1]
    def tearDown(self):
        self.a.cancel_dispatch();self.server.shutdown();self.server.server_close()
    def post(self,path,data):
        q=urllib.request.Request(self.base+'/api/'+path,data=json.dumps(data).encode(),headers={'Content-Type':'application/json','Origin':self.base})
        return json.load(self.op.open(q,timeout=12))
    def refresh(self):return json.load(self.op.open(self.base+'/api/state',timeout=12))
    def edge(self,path,data=None,origin=None):
        d={'token':self.secret,'owner':self.owner,'url':self.url}|(data or {})
        q=urllib.request.Request(self.base+'/edge/'+path,data=json.dumps(d).encode(),headers={'Content-Type':'application/json','Origin':origin or self.origin})
        with urllib.request.urlopen(q,timeout=12) as r:
            self.assertEqual(r.headers['Access-Control-Allow-Origin'],origin or self.origin)
            return json.load(r)
    def pair(self):self.assertTrue(self.edge('pair')['paired'])
    def claim(self):
        for _ in range(3):
            job=self.edge('claim')['job']
            if job:return job
        self.fail('No queued job')
    def wait_finished(self):
        for _ in range(100):
            if self.a.dispatcher.active is None:return
            time.sleep(.03)
        self.fail('dispatch did not complete')
    def test_three_host_rounds_mixed_mode(self):
        self.pair()
        for n in range(1,4):
            s=self.post('send',{'body':'第'+str(n)+'句'})
            self.assertEqual(s['expected'],'DSH');self.assertIn('DSH 回复',s['manual_instruction'])
            ai(self.a.api,s,'DSH',n*2-1,n,'GPT')
            self.refresh()
            j=self.claim()
            self.assertIn('GPT 回复',j['instruction'])
            self.assertIn('turn='+str(n*2),j['instruction'])
            self.assertTrue(self.edge('permit',{'nonce':j['nonce']})['permit'])
            self.assertFalse(self.edge('permit',{'nonce':j['nonce']})['permit'])
            self.assertTrue(self.edge('finish',{'nonce':j['nonce'],'result':'sent'})['ok'])
            self.wait_finished()
            ai(self.a.api,s,'GPT',n*2,n,'host')
            s=self.refresh();self.assertEqual(s['phase'],'waiting_host')
            self.assertIsNone(self.a.edge.job)
    def test_three_rounds_both_adapters_simulated(self):
        from test_v22 import bindings
        self.pair();self.a.dsh_auto=True;self.a.bindings=bindings()
        delivered=[]
        self.a.bridge=lambda b,mode,instruction,guard:(delivered.append(instruction) or {"kind":"sent"})
        for n in range(1,4):
            s=self.post('send',{'body':'自动测试'+str(n)})
            self.wait_finished()
            self.assertEqual(len(delivered),n)
            self.assertIn('turn='+str(n*2-1),delivered[-1])
            ai(self.a.api,s,'DSH',n*2-1,n,'GPT')
            self.refresh();j=self.claim()
            self.assertTrue(self.edge('permit',{'nonce':j['nonce']})['permit'])
            self.assertTrue(self.edge('finish',{'nonce':j['nonce'],'result':'sent'})['ok'])
            self.wait_finished()
            ai(self.a.api,s,'GPT',n*2,n,'host')
            self.assertEqual(self.refresh()['phase'],'waiting_host')
            self.assertIsNone(self.a.edge.job)
        self.assertEqual(len(delivered),3)
    def test_stop_before_permit(self):
        self.pair();s=self.post('send',{'body':'测试','first':'GPT'});j=self.claim()
        self.post('stop',{})
        self.assertFalse(self.edge('permit',{'nonce':j['nonce']})['permit'])
        self.wait_finished();self.assertTrue(self.a.cancel.is_set())
        self.assertEqual(self.refresh()['phase'],'stopped')
    def test_wrong_origin_and_path(self):
        with self.assertRaises(urllib.error.HTTPError):self.edge('pair',origin='https://example.com')
        self.pair()
        with self.assertRaises(urllib.error.HTTPError):self.edge('claim',{'url':self.url+'x'})
        with self.assertRaises(urllib.error.HTTPError):self.edge('claim',origin='chrome-extension://'+'b'*32)
        with self.assertRaises(urllib.error.HTTPError):self.edge('claim',{'token':'wrong'})
    def test_actual_reply_before_permit(self):
        self.pair();s=self.post('send',{'body':'测试','first':'GPT'});j=self.claim()
        ai(self.a.api,s,'GPT',1,1,'DSH')
        self.assertFalse(self.edge('permit',{'nonce':j['nonce']})['permit'])
        self.assertTrue(self.edge('finish',{'nonce':j['nonce'],'result':'canceled'})['ok'])
        self.wait_finished();self.assertEqual(self.refresh()['expected'],'DSH')
    def test_no_dispatch_without_host(self):
        self.pair()
        self.assertIsNone(self.a.edge.job);self.assertFalse(self.a.dispatcher.armed)
    def test_unpair_revokes_code(self):
        self.pair();self.post('edge-unpair',{})
        with self.assertRaises(urllib.error.HTTPError):self.edge('claim')
    def test_dsh_name_binding(self):
        b={'title':'DSH','root_name':'DSH','header_id':'unique-conversation','composer_name':'输入消息','send_name':'发送','idle_name':'idle'}
        self.assertTrue(valid_binding(b));self.assertFalse(valid_binding(dict(b,root_name='')));self.assertFalse(valid_binding(dict(b,header_id='')))
if __name__=='__main__':unittest.main()
