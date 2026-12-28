"""Offline regression for the public configuration adaptation; no real account access."""
import os
import unittest
from unittest.mock import patch, Mock
from mailbox_api import MailError
from core import Repo, send_host
from dispatch import turn_instruction, turn_key
from test_v22 import Memory

class PublicConfigTests(unittest.TestCase):
    def test_required_user_configuration(self):
        with patch.dict(os.environ, {}, clear=True):
            with self.assertRaises(MailError):
                Repo("test-token")
        for bad in ("https://example.com/owner/repo", "owner/..", "a/b/c", "a/b?q=1"):
            with self.assertRaises(MailError):
                Repo("test-token", bad)

    def test_private_main_only(self):
        with patch.dict(os.environ, {"CHATROOM_MAILBOX_REPO": "sample-user/mailbox"}):
            r = Repo("test-token")
        for data in ({"full_name":"sample-user/mailbox","private":False,"default_branch":"main"},
                     {"full_name":"sample-user/other","private":True,"default_branch":"main"},
                     {"full_name":"sample-user/mailbox","private":True,"default_branch":"dev"}):
            with patch.object(r, "call", return_value=data):
                with self.assertRaises(MailError):
                    r.verify()
        with patch.object(r, "call", return_value={"full_name":r.repo,"private":True,"default_branch":"main"}):
            r.verify()

    def test_http_urls_and_instruction_use_same_mailbox(self):
        r = Repo("test-token", "sample-user/mailbox")
        response = Mock()
        response.__enter__ = Mock(return_value=response)
        response.__exit__ = Mock(return_value=False)
        response.read.return_value = b'{}'
        with patch.object(r._opener, "open", return_value=response) as call:
            r.call("GET", "")
            self.assertEqual(call.call_args.args[0].full_url, "https://api.github.com/repos/sample-user/mailbox")
            r.call("GET", "git/blobs/"+"a"*40)
            self.assertEqual(call.call_args.args[0].full_url, "https://api.github.com/repos/sample-user/mailbox/git/blobs/"+"a"*40)
        mem=Memory()
        mem.repo=r.repo
        s=send_host(mem,"example")[0]
        self.assertIn("sample-user/mailbox",turn_instruction(s,turn_key(s)))

if __name__ == "__main__":
    unittest.main()
