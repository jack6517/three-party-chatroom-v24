import unittest
from browser_relay import BrowserRelay

class TestBrowserRelay(unittest.TestCase):
    def setUp(self):
        self.now=0
        self.relay=BrowserRelay(clock=lambda:self.now)
        self.t=self.relay.token
        self.o="test-connection-1234"
        self.p="https://chatgpt.com/c/test-original"
        self.k=("session-one",2,"GPT")
    def pair(self):self.assertTrue(self.relay.pair(self.t,self.o,self.p))
    def job(self):
        self.pair()
        n=self.relay.submit(self.k,"仅授权的接话指令")
        return n
    def claim(self):return self.relay.claim(self.t,self.o,self.p)
    def permit(self,n,check=lambda k: True):return self.relay.permit(self.t,self.o,self.p,n,check)
    def finish(self,n,result):return self.relay.finish(self.t,self.o,self.p,n,result)
    def test_bad_pair(self):
        for t,p in [("wrong",self.p),(self.t,"https://chatgpt.com/"),(self.t,"https://chatgpt.com.example/c/x"),(self.t,self.p+"?token=x")]:
            self.assertFalse(self.relay.pair(t,self.o,p))
    def test_wrong_target(self):
        n=self.job()
        self.assertIsNone(self.relay.claim(self.t,self.o,self.p+"-other"))
        self.assertEqual(self.claim()["nonce"],n)
    def test_claim_once(self):
        n=self.job();self.assertEqual(self.claim()["nonce"],n);self.assertIsNone(self.claim())
    def test_single_job(self):
        self.job();self.assertRaises(RuntimeError,self.relay.submit,self.k,"another")
    def test_permit_once_and_success(self):
        n=self.job();self.claim();self.assertTrue(self.permit(n));self.assertFalse(self.permit(n));self.assertTrue(self.finish(n,"sent"));self.assertEqual(self.relay.take_result(n),"sent")
    def test_cannot_confirm_without_permit(self):
        n=self.job();self.claim();self.assertFalse(self.finish(n,"sent"))
    def test_stop_or_turn_changed(self):
        n=self.job();self.claim();self.assertFalse(self.permit(n,lambda k: False));self.assertTrue(self.finish(n,"canceled"));self.assertEqual(self.relay.take_result(n),"canceled")
    def test_stop_race(self):
        n=self.job();self.claim()
        def check(k):self.relay.cancel();return True
        self.assertFalse(self.permit(n,check));self.assertEqual(self.relay.take_result(n),"canceled")
    def test_stop_after_permit(self):
        n=self.job();self.claim();self.permit(n);self.relay.cancel();self.assertEqual(self.relay.take_result(n),"uncertain")
    def test_timeout_after_claim(self):
        n=self.job();self.claim();self.now=31;self.assertEqual(self.relay.take_result(n),"uncertain")
    def test_timeout_before_claim(self):
        n=self.job();self.now=31;self.assertIsNone(self.claim());self.assertEqual(self.relay.take_result(n),"busy")
    def test_unpair(self):
        self.pair();token=self.relay.rearm_pairing();self.assertNotEqual(token,self.t);self.assertFalse(self.relay.pair(self.t,self.o,self.p))

if __name__=="__main__":unittest.main()
