"""Run the Git data write path against a temporary real local Git object store.
No real GitHub, secrets or model calls. Simulates the GitHub REST transport.
"""
import base64, os, pathlib, shutil, subprocess, tempfile, unittest
from mailbox_api import GitHub,MailError

@unittest.skipUnless(shutil.which("git"),"git not installed; local object-store smoke test skipped")
class RealGitObjectStore(unittest.TestCase):
    def test_actual_commit_and_concurrent_stop(self):
        with tempfile.TemporaryDirectory() as temp:
            root=pathlib.Path(temp);repo=root/"repo";repo.mkdir()
            env=dict(os.environ,GIT_AUTHOR_NAME="Test",GIT_AUTHOR_EMAIL="test@example.invalid",GIT_COMMITTER_NAME="Test",GIT_COMMITTER_EMAIL="test@example.invalid")
            def git(*args,data=None,extra=None):
                return subprocess.run(["git","-C",str(repo),*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,check=True,env=env|(extra or {})).stdout
            def txt(*args,**kwargs):return git(*args,**kwargs).decode().strip()
            git("init","-b","main");git("commit","--allow-empty","-m","test mailbox")
            api=GitHub("test-only","test-owner/test-room")
            def head():return txt("rev-parse","refs/heads/main")
            def create_tree(base,entries):
                index=str(root/"temporary-index")
                pathlib.Path(index).unlink(missing_ok=True)
                e={"GIT_INDEX_FILE":index}
                git("read-tree",base,extra=e)
                for entry in entries:git("update-index","--add","--cacheinfo",entry["mode"],entry["sha"],entry["path"],extra=e)
                return txt("write-tree",extra=e)
            race=[False]
            def rest(method,path,payload=None,missing=False):
                if method=="GET" and path=="git/ref/heads/main":return {"ref":"refs/heads/main","object":{"sha":head()}}
                if method=="GET" and path.startswith("git/commits/"):return {"tree":{"sha":txt("show","-s","--format=%T",path.split("/")[-1])}}
                if method=="GET" and path.startswith("git/trees/"):
                    sha=path.split("/")[-1].split("?")[0]
                    names=git("ls-tree","-r","--name-only","-z",sha).decode().split("\0")
                    return {"tree":[{"path":x} for x in names if x],"truncated":False}
                if method=="POST" and path=="git/blobs":
                    return {"sha":txt("hash-object","-w","--stdin",data=base64.b64decode(payload["content"]))}
                if method=="POST" and path=="git/trees":
                    return {"sha":create_tree(payload["base_tree"],payload["tree"])}
                if method=="POST" and path=="git/commits":
                    return {"sha":txt("commit-tree",payload["tree"],"-p",payload["parents"][0],"-m",payload["message"])}
                if method=="PATCH" and path=="git/refs/heads/main":
                    assert payload["force"] is False
                    if race[0]:
                        # An outside STOP lands after the final head check.
                        git("reset","--hard","main")  # external writer starts at latest committed tree
                        (repo/"STOP").write_text("stop")
                        git("add","STOP");git("commit","-m","external STOP")
                    current=head()
                    try:
                        git("merge-base","--is-ancestor",current,payload["sha"])
                        git("update-ref","refs/heads/main",payload["sha"],current)
                    except subprocess.CalledProcessError:raise MailError("non-fast-forward")
                    return {"object":{"sha":head()}}
                raise AssertionError((method,path))
            api.call=rest
            first="to_dsh/0001_2026-01-01_回复.md"
            api.create_reply_at_head(head(),first,"实际内容\n",lambda:False)
            self.assertEqual(git("show","main:"+first).decode(),"实际内容\n")
            second="to_gpt/0001_2026-01-01_回复.md";race[0]=True
            with self.assertRaises(MailError):api.create_reply_at_head(head(),second,"不应写入",lambda:False)
            names=git("ls-tree","-r","--name-only","-z","main").decode().split("\0")
            self.assertIn("STOP",names);self.assertIn(first,names);self.assertNotIn(second,names)
