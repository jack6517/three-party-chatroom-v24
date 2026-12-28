"""Test the Windows adapter invocation without executing PowerShell on Linux."""
import base64,json,unittest
from unittest.mock import patch
from types import SimpleNamespace
from app import App,ROOT,valid_binding
BINDING={"title":"Example session — DeepSeek Harness","root_name":"Example session — DeepSeek Harness",
"header_id":"dsh-session-panel-toggle-session-test-fixture",
"header_name":"","composer_name":"发消息或创建任务, / 调用指令, @ 文件或对话",
"composer_class":"GRgSLq_input","send_name":"发送消息","idle_name":"添加文件或调用指令"}
class BridgeCommandTests(unittest.TestCase):
    def setUp(self):self.app=App(preview=True)
    def run_bridge(self,response,mode="probe"):
        with patch("app.sys.platform","win32"),patch("app.subprocess.run",return_value=response) as run:
            result=self.app.bridge(BINDING,mode,"中文\n内容","guard")
        return result,run.call_args
    def test_verified_binding(self):self.assertTrue(valid_binding(BINDING))
    def test_encoded_source_and_separate_stdin(self):
        result,call=self.run_bridge(SimpleNamespace(returncode=0,stdout=b'{"kind":"ready"}',stderr=b''))
        args=call.args[0]
        self.assertEqual(args[:5],["powershell.exe","-NoProfile","-NonInteractive","-STA","-EncodedCommand"])
        self.assertEqual(base64.b64decode(args[5]).decode("utf-16le"),(ROOT/"bridge.ps1").read_text(encoding="utf-8-sig"))
        req=json.loads(call.kwargs["input"].decode("ascii"))
        self.assertEqual(req["text"],"中文\n内容")
        self.assertEqual(req["mode"],"probe")
        self.assertLess(len(args[5]),32000)
        self.assertNotIn("-ExecutionPolicy",args)
        self.assertEqual(result["kind"],"ready")
    def test_actual_busy_response(self):
        result,_=self.run_bridge(SimpleNamespace(returncode=0,stdout=b'{"kind":"busy","message":"Generation in progress."}',stderr=b''))
        self.assertEqual(result["kind"],"busy")
    def test_policy_failure_does_not_retry(self):
        result,call=self.run_bridge(SimpleNamespace(returncode=1,stdout=b'',stderr=b'running scripts is disabled on this system'))
        self.assertEqual(result["kind"],"failed")
        self.assertIn("不会更改策略",result["message"])
    def test_uncertain_send_on_crash(self):
        result,_=self.run_bridge(SimpleNamespace(returncode=1,stdout=b'',stderr=b'unknown'),"send")
        self.assertEqual(result["kind"],"uncertain")
    def test_stage_coded_paste_failure(self):
        result,_=self.run_bridge(SimpleNamespace(returncode=0,stdout=b'{"kind":"uncertain","code":"PASTE_VERIFY"}',stderr=b''),"send")
        self.assertEqual(result["kind"],"uncertain")
        self.assertIn("未点击发送",result["message"])
    def test_foreground_failure_no_send(self):
        result,_=self.run_bridge(SimpleNamespace(returncode=0,stdout=b'{"kind":"failed","code":"FOCUS"}',stderr=b''),"send")
        self.assertEqual(result["kind"],"failed")
        self.assertIn("未粘贴",result["message"])
    def test_bundled_paste_adapter_guard_shape(self):
        source=(ROOT/"bridge.ps1").read_text(encoding="utf-8-sig")
        self.assertNotIn(".SetValue(",source)
        self.assertEqual(source.count("::SendWait('^v')"),1)
        self.assertEqual(source.count(".Invoke()"),1)
        self.assertIn("GetForegroundWindow()",source)
        self.assertIn("GetClipboardSequenceNumber()",source)
        self.assertIn("SetDataObject($oldData",source)
        self.assertIn("(Canonical $value.Current.Value) -cne $wanted",source)
        self.assertLess(source.index("if (-not (Permitted)) { throw"),source.index("::SendWait('^v')"))
        self.assertLess(source.index("if (-not $pasteVerified)"),source.index(".Invoke()"))
if __name__=="__main__":unittest.main()
