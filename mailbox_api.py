# -*- coding: utf-8 -*-
"""三方聊天室：只连接指定私人信箱，不访问其他本地文件或聊天记录。"""
import base64
import ctypes
import datetime as dt
import json
import os
import re
import ssl
import sys
import threading
import uuid
import urllib.error
import urllib.parse
import urllib.request
from concurrent.futures import ThreadPoolExecutor

FOLDERS = {"to_dsh": "GPT", "to_gpt": "DSH", "from_host": "用户"}
HEAD = re.compile(r"^\d{4,}_\d{4}-\d{2}-\d{2}_.+\.md$")
POLL_MS = 10000
MAX_BYTES = 65536
TZ = dt.timezone(dt.timedelta(hours=8))


class MailError(Exception):
    pass


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        raise MailError("GitHub 返回了重定向，已拒绝转发凭据。")


class GitHub:
    def __init__(self, token, repo=None):
        repo = (repo if repo is not None else os.environ.get("CHATROOM_MAILBOX_REPO", "")).strip()
        if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+", repo) or repo.split("/")[1] in (".", ".."):
            raise MailError("请先设置 CHATROOM_MAILBOX_REPO 为自己的私人信箱 owner/repo。")
        self.repo = repo
        if not isinstance(token, str) or not token.strip():
            raise MailError("请提供有效的 GitHub 凭据。")
        self._token = token.strip()
        self._opener = urllib.request.build_opener(NoRedirect(), urllib.request.HTTPSHandler(context=ssl.create_default_context()))
        self.cache = {}

    def call(self, method, path, payload=None, missing=False):
        url = "https://api.github.com/repos/" + self.repo + ("/" + path.lstrip("/") if path else "")
        req = urllib.request.Request(url, method=method,
            headers={"Authorization": "Bearer " + self._token,
                     "Accept": "application/vnd.github+json",
                     "X-GitHub-Api-Version": "2022-11-28",
                     "User-Agent": "ThreePartyMailbox/1.0",
                     "Content-Type": "application/json"},
            data=json.dumps(payload, ensure_ascii=False).encode() if payload is not None else None)
        try:
            with self._opener.open(req, timeout=12) as res:
                return json.loads(res.read(4 * 1024 * 1024).decode("utf-8"))
        except urllib.error.HTTPError as e:
            if e.code == 404 and missing:
                return None
            messages = {401: "凭据无效或已过期。", 403: "权限不足或达到 GitHub 请求限制。",
                        404: "找不到信箱或无权限访问。", 409: "仓库有并发修改，请刷新后重试。",
                        422: "文件已存在或内容冲突，请刷新后重试。", 429: "GitHub 限流，请稍后刷新。"}
            raise MailError(messages.get(e.code, f"GitHub 响应 HTTP {e.code}。")) from None
        except (urllib.error.URLError, TimeoutError, OSError):
            raise MailError("暂时无法连接 GitHub，请检查网络后重试。") from None

    def verify(self):
        data = self.call("GET", "")
        if data.get("full_name") != self.repo or not data.get("private") or data.get("default_branch") != "main":
            raise MailError("仓库身份或私人状态不符合要求，已停止。")

    def get(self, path, missing=False):
        r = self.call("GET", "contents/" + urllib.parse.quote(path, safe="/") + "?ref=main", missing=missing)
        if r is None:
            return None
        if r.get("type") != "file" or r.get("size", 0) > MAX_BYTES or r.get("encoding") != "base64":
            raise MailError("文件类型或大小不受支持。")
        return {"sha": r["sha"], "text": base64.b64decode(r["content"]).decode("utf-8")}

    def put(self, path, text, sha=None):
        raw = text.encode("utf-8")
        if len(raw) > MAX_BYTES:
            raise MailError("消息过长。")
        body = {"message": "Mailbox: " + path, "branch": "main", "content": base64.b64encode(raw).decode()}
        if sha:
            body["sha"] = sha
        return self.call("PUT", "contents/" + urllib.parse.quote(path, safe="/"), body)

    def delete(self, path, sha):
        return self.call("DELETE", "contents/" + urllib.parse.quote(path, safe="/"),
                         {"message": "Mailbox: release STOP", "branch": "main", "sha": sha})

    def tree(self):
        r = self.call("GET", "git/trees/main?recursive=1")
        if r.get("truncated"):
            raise MailError("信箱目录过大，请先归档；未使用不完整结果。")
        return {f["path"]: f["sha"] for f in r["tree"] if f.get("type") == "blob"}

    def reply_head(self):
        r=self.call("GET","git/ref/heads/main")
        sha=r.get("object",{}).get("sha","")
        if r.get("ref")!="refs/heads/main" or not re.fullmatch(r"[0-9a-f]{40}",sha):
            raise MailError("无法确认 main 当前版本。")
        return sha

    def create_reply_at_head(self,head,path,text,stopped):
        # Build a new Git commit without changing the branch; only a non-force
        # fast-forward ref update exposes it. Never override an intervening STOP.
        if not re.fullmatch(r"[0-9a-f]{40}",head) or not re.fullmatch(r"(?:to_dsh|to_gpt)/\d{4,}_\d{4}-\d{2}-\d{2}_回复\.md",path):
            raise MailError("无效回信路径。")
        if stopped() or self.reply_head()!=head:raise MailError("信箱已变化或已停止，未写回。")
        parent=self.call("GET","git/commits/"+head)
        base=parent.get("tree",{}).get("sha","")
        if not re.fullmatch(r"[0-9a-f]{40}",base):raise MailError("无法确认信箱树。")
        base_tree=self.call("GET","git/trees/"+base+"?recursive=1")
        if base_tree.get("truncated") or not isinstance(base_tree.get("tree"),list):raise MailError("信箱目录不完整。")
        if any(e["path"] in ("STOP",path) for e in base_tree["tree"]):raise MailError("已停止或回信槽位已占用。")
        blob=self.call("POST","git/blobs",{"content":base64.b64encode(text.encode()).decode(),"encoding":"base64"})["sha"]
        tree=self.call("POST","git/trees",{"base_tree":base,"tree":[{"path":path,"mode":"100644","type":"blob","sha":blob}]})["sha"]
        commit=self.call("POST","git/commits",{"message":"Mailbox: local reply","tree":tree,"parents":[head]})["sha"]
        if stopped() or self.reply_head()!=head:raise MailError("信箱已变化或已停止，未写回。")
        # GitHub rejects non-fast-forward updates if a competing writer advanced main.
        # External force-pushes/branch rewinds are unsupported.
        r=self.call("PATCH","git/refs/heads/main",{"sha":commit,"force":False})
        if r.get("object",{}).get("sha")!=commit:raise MailError("提交状态未确认；刷新核对，勿重发。")

    def cached(self, path, sha):
        k = (path, sha)
        if k not in self.cache:
            f = self.get(path)
            if f["sha"] != sha:
                raise MailError("刷新期间文件变化，请稍后刷新。")
            self.cache[k] = f["text"]
        return self.cache[k]


def credential_read(target):
    """Read exactly one explicitly specified Windows Generic Credential; no enumeration."""
    if sys.platform != "win32":
        raise MailError("此功能需要 Windows；也可在本次会话中输入 Token。")
    from ctypes import wintypes
    class CREDENTIAL(ctypes.Structure):
        _fields_ = [("Flags", wintypes.DWORD), ("Type", wintypes.DWORD),
                    ("TargetName", wintypes.LPWSTR), ("Comment", wintypes.LPWSTR),
                    ("LastWritten", wintypes.FILETIME), ("CredentialBlobSize", wintypes.DWORD),
                    ("CredentialBlob", ctypes.POINTER(ctypes.c_ubyte)), ("Persist", wintypes.DWORD),
                    ("AttributeCount", wintypes.DWORD), ("Attributes", ctypes.c_void_p),
                    ("TargetAlias", wintypes.LPWSTR), ("UserName", wintypes.LPWSTR)]
    adv = ctypes.WinDLL("Advapi32.dll", use_last_error=True)
    read = adv.CredReadW
    read.argtypes = [wintypes.LPCWSTR, wintypes.DWORD, wintypes.DWORD, ctypes.POINTER(ctypes.POINTER(CREDENTIAL))]
    read.restype = wintypes.BOOL
    free = adv.CredFree
    free.argtypes = [ctypes.c_void_p]
    ptr = ctypes.POINTER(CREDENTIAL)()
    if not read(target.strip(), 1, 0, ctypes.byref(ptr)):
        raise MailError("没有找到指定的 Windows 通用凭据，请向用户确认凭据目标名。")
    try:
        raw = ctypes.string_at(ptr.contents.CredentialBlob, ptr.contents.CredentialBlobSize)
        for enc in ("utf-16-le", "utf-8"):
            try:
                token = raw.decode(enc).strip("\x00 \r\n")
                if re.fullmatch(r"(?:github_pat_|ghp_)[A-Za-z0-9_]+", token):
                    return token
            except UnicodeError:
                pass
        raise MailError("这个凭据不是可识别的 GitHub PAT 格式。")
    finally:
        free(ptr)


def now():
    return dt.datetime.now(TZ)

def parse_message(path, raw):
    folder = path.split("/")[0]
    filename = path.split("/")[-1]
    fields = {}
    body = raw
    if raw.startswith("---\n"):
        lines = raw.splitlines()
        try:
            end = lines[1:].index("---") + 1
            for line in lines[1:end]:
                if ":" in line:
                    k, v = line.split(":", 1)
                    fields[k.strip()] = v.strip()
            body = "\n".join(lines[end+1:]).strip()
        except ValueError:
            pass
    stamp = fields.get("timestamp", filename.split("_")[1] if "_" in filename else "")
    return {"path": path, "speaker": FOLDERS[folder], "session_id": fields.get("session_id"),
            "status": fields.get("status", "reply"), "timestamp": stamp, "body": body,
            "reply_to": fields.get("reply_to", ""), "turn": fields.get("turn", "")}

def validate_session(doc):
    if not isinstance(doc, dict) or doc.get("version") != 1 or not isinstance(doc.get("session_id"), str):
        raise MailError("SESSION.json 格式无法识别，已停止。")
    if doc.get("first_speaker") not in ("DSH", "GPT") or type(doc.get("max_ai_messages")) is not int or not 1 <= doc["max_ai_messages"] <= 20:
        raise MailError("会话轮次设置无效，已停止。")
    return doc

def snapshot(api):
    tree = api.tree()
    session = None
    if "SESSION.json" in tree:
        try:
            session = validate_session(json.loads(api.cached("SESSION.json", tree["SESSION.json"])))
        except (ValueError, UnicodeError):
            raise MailError("SESSION.json 内容无效，已停止。") from None
    messages = []
    for path, sha in tree.items():
        parts = path.split("/")
        if len(parts) == 2 and parts[0] in FOLDERS and HEAD.fullmatch(parts[1]):
            messages.append(parse_message(path, api.cached(path, sha)))
    # Reply links order the older one-round test even when it lacks timestamps.
    messages.sort(key=lambda m: (m["timestamp"], 0 if m["speaker"] == "DSH" else 1 if m["speaker"] == "GPT" else 2, m["path"]))
    return {"tree": tree, "session": session, "messages": messages, "stop": "STOP" in tree}

def current_messages(s):
    return [m for m in s["messages"] if s["session"] and m["session_id"] == s["session"]["session_id"]]

def status(s):
    if s["stop"]:
        return "已停止"
    if not s["session"]:
        return "未开始"
    ai = [m for m in current_messages(s) if m["speaker"] != "用户"]
    try:
        ai.sort(key=lambda m: int(m["turn"]))
        expect = s["session"]["first_speaker"]
        for number, msg in enumerate(ai, 1):
            if int(msg["turn"]) != number or msg["speaker"] != expect or msg["status"] not in ("reply", "end"):
                return "轮次冲突，已暂停"
            expect = "DSH" if expect == "GPT" else "GPT"
    except (ValueError, TypeError):
        return "轮次格式错误，已暂停"
    if any(m["status"] == "end" for m in ai):
        return "话题结束"
    if len(ai) >= s["session"]["max_ai_messages"]:
        return "已达轮数上限"
    expected = s["session"]["first_speaker"] if not ai else ("DSH" if ai[-1]["speaker"] == "GPT" else "GPT")
    return "等待" + expected

def start_session(api, first, limit):
    current = snapshot(api)
    if not current["stop"] and (status(current).startswith("等待") or "暂停" in status(current)):
        raise MailError("上一个会话还在等待，请先停止。")
    # Keep a barrier throughout the session switch. Never remove STOP if other writes fail.
    if "STOP" not in current["tree"]:
        api.put("STOP", "Owner: session switch.\n")
    marker = api.get("STOP")
    old = api.get("SESSION.json", missing=True)
    session = {"version": 1, "session_id": now().strftime("%Y%m%d-%H%M%S-") + uuid.uuid4().hex[:8],
               "started_at": now().isoformat(timespec="seconds"), "first_speaker": first,
               "max_ai_messages": int(limit)}
    validate_session(session)
    api.put("SESSION.json", json.dumps(session, ensure_ascii=False, indent=2) + "\n", old["sha"] if old else None)
    api.delete("STOP", marker["sha"])
    return snapshot(api)

def stop_session(api):
    try:
        if api.get("STOP", missing=True) is None:
            api.put("STOP", "Owner requested stop at " + now().isoformat(timespec="seconds") + "\n")
    except MailError:
        # Concurrent creation may have won; verify instead of pretending success.
        if api.get("STOP", missing=True) is None:
            raise
    if api.get("STOP", missing=True) is None:
        raise MailError("停止标记未能确认，请在两个原会话中手动停止。")
    return snapshot(api)

def host_send(api, body):
    body = body.strip()
    if not body:
        raise MailError("先写一句话再发送。")
    if len(body) > 3000:
        raise MailError("每条消息最多 3000 字。")
    s = snapshot(api)
    if not status(s).startswith("等待"):
        raise MailError("当前没有进行中的会话。")
    seqs = [int(p.split("/")[1].split("_")[0]) for p in s["tree"] if p.startswith("from_host/") and HEAD.fullmatch(p.split("/")[-1])]
    path = f"from_host/{max(seqs, default=0)+1:04d}_{now().date()}_发言.md"
    text = (f"---\nsession_id: {s['session']['session_id']}\ntimestamp: {now().isoformat(timespec='microseconds')}\nstatus: reply\n---\n\n" + body + "\n")
    if api.get("STOP", missing=True) is not None:
        raise MailError("主人已停止会话，本条未发送。")
    live = api.get("SESSION.json")
    if json.loads(live["text"])["session_id"] != s["session"]["session_id"]:
        raise MailError("会话已经改变，本条未发送。")
    api.put(path, text)
    return snapshot(api)

def instruction(session, repo=None):
    return (f"请在当前原会话中接入三方信箱，不开新会话。仓库 {repo or os.environ.get('CHATROOM_MAILBOX_REPO', '<用户指定的私人信箱>')}，"
            "先读 CHATROOM.md、SESSION.json 并检查 STOP；只读本会话消息，不看其他文件。"
            f"本轮 session_id={session['session_id']}，先发言的是{session['first_speaker']}，"
            f"AI 发言总上限 {session['max_ai_messages']} 条。严格轮流，一次只回一条；自然结束写 status: end。"
            "每次发送前重新检查 STOP、会话编号、轮数和是否轮到自己。仅运行期间每10至15秒查一次，"
            "最长等60秒无新消息则退出并告诉用户；不要启动后台任务或定时唤醒。")

