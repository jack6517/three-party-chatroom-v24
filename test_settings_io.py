import errno,json,tempfile,pathlib,unittest
from unittest.mock import patch
from settings_io import write_settings,SettingsWriteError
from app import App
from test_v22 import Memory
from core import send_host
from dispatch import turn_key

class SettingsTests(unittest.TestCase):
    def test_atomic_replacement(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'settings.json'
            write_settings(p,{'a':1})
            write_settings(p,{'a':2})
            self.assertEqual(json.loads(p.read_text()),{'a':2})
            self.assertEqual(list(p.parent.iterdir()),[p])
    def test_transient_lock_retried(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'settings.json'
            import settings_io
            actual=settings_io.os.replace
            calls=[]
            def flaky(src,dst):
                calls.append(src)
                if len(calls)<=3:raise PermissionError(errno.EACCES,'locked')
                return actual(src,dst)
            with patch('settings_io.os.replace',side_effect=flaky):
                write_settings(p,{'a':3},sleep=lambda t:None)
            self.assertEqual(len(calls),4);self.assertEqual(json.loads(p.read_text()),{'a':3})
    def test_permanent_failure_preserves_previous(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'settings.json'
            write_settings(p,{'old':1})
            with patch('settings_io.os.replace',side_effect=PermissionError(errno.EACCES,'private path')):
                with self.assertRaises(SettingsWriteError) as err:
                    write_settings(p,{'new':2},sleep=lambda t:None)
            self.assertIn('原子替换',str(err.exception))
            self.assertIn('errno',str(err.exception));self.assertNotIn('private path',str(err.exception))
            self.assertEqual(json.loads(p.read_text()),{'old':1})
            self.assertEqual(list(p.parent.iterdir()),[p])
    def test_migration_without_touching_old(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d)
            old=root/'old'/'v21.json';new=root/'new'/'settings.json'
            k=('old-session',7,'GPT')
            data={'credential_target':'existing-target','bindings':{},'auto':False,'attempts':[list(k)]}
            old.parent.mkdir();old.write_text(json.dumps(data),encoding='utf-8')
            before=old.read_bytes()
            a=App(config_path=new,legacy_config_path=old)
            self.assertEqual(a.credential_target,'existing-target');self.assertIn(k,a.dispatcher.known)
            a.save_settings()
            self.assertEqual(old.read_bytes(),before)
            self.assertIn(list(k),json.loads(new.read_text())['attempts'])
            a2=App(config_path=new,legacy_config_path=old)
            self.assertIn(k,a2.dispatcher.known)
    def test_corrupt_legacy_not_silently_overwritten(self):
        with tempfile.TemporaryDirectory() as d:
            root=pathlib.Path(d);old=root/'v21.json';new=root/'settings.json'
            old.write_text('corrupt')
            a=App(config_path=new,legacy_config_path=old)
            self.assertTrue(a.settings_load_failed)
            with self.assertRaises(SettingsWriteError):a.save_settings()
            self.assertFalse(new.exists());self.assertEqual(old.read_text(),'corrupt')
    def test_failed_preflight_never_queues_edge(self):
        with tempfile.TemporaryDirectory() as d:
            a=App(config_path=pathlib.Path(d)/'settings.json')
            a.api=Memory();a.open=True
            a.edge.pair(a.edge.token,'test-browser-owner','https://chatgpt.com/c/test')
            s=send_host(a.api,'测试','GPT')[0]
            a.dispatcher.arm(s['session']['session_id']);k=a.dispatcher.decide(s,True,True)
            with patch('app.write_settings',side_effect=SettingsWriteError('模拟写入',PermissionError(errno.EACCES,'lock'))):
                a.dispatch(k)
            self.assertIsNone(a.edge.job)
            self.assertNotIn(k,a.dispatcher.known)
            self.assertIn('未递送',a.dispatcher.status['GPT'])
            self.assertTrue(a.dispatcher.can_retry(s))
    def test_postwrite_failure_retains_durable_preflight(self):
        with tempfile.TemporaryDirectory() as d:
            p=pathlib.Path(d)/'settings.json'
            a=App(config_path=p);a.api=Memory();a.open=True;a.edge.pair(a.edge.token,'test-browser-owner','https://chatgpt.com/c/test')
            s=send_host(a.api,'测试','GPT')[0]
            a.dispatcher.arm(s['session']['session_id']);k=a.dispatcher.decide(s,True,True)
            # Simulate a send result; final save errors, original marker on disk remains.
            def edge_wait(n):
                a.edge.claim(a.edge.token,'test-browser-owner','https://chatgpt.com/c/test')
                a.edge.permit(a.edge.token,'test-browser-owner','https://chatgpt.com/c/test',n,lambda k:True)
                a.edge.finish(a.edge.token,'test-browser-owner','https://chatgpt.com/c/test',n,'sent')
                self.assertEqual(a.edge.take_result(n),'sent')
                return {'kind':'sent'}
            a.edge_wait=edge_wait
            calls=[]
            def writer(p,d):
                calls.append(1)
                if len(calls)>1:raise SettingsWriteError('模拟替换',PermissionError(errno.EACCES,'lock'))
                write_settings(p,d)
            with patch('app.write_settings',side_effect=writer):a.dispatch(k)
            self.assertIn(list(k),json.loads(p.read_text())['attempts'])
            self.assertIn('勿重复发送',a.dispatcher.status['GPT'])
if __name__=='__main__':unittest.main()
