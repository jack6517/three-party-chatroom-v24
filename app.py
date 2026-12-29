# -*- coding: utf-8 -*-
"""Local Windows app. No model API keys. GitHub credentials stay in this process."""
import argparse, base64, json, os, pathlib, secrets, subprocess, sys, threading, time, urllib.parse, webbrowser, tempfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from core import *
from mailbox_api import credential_read
from dispatch import TurnDispatch, turn_key, turn_instruction
from browser_relay import BrowserRelay
from local_reply import instruction as local_instruction, commit_reply
from settings_io import write_settings, SettingsWriteError
import re

ROOT=pathlib.Path(getattr(sys,"_MEIPASS",pathlib.Path(__file__).parent))
BINDING_FIELDS=("title","header_id","header_name","composer_id","send_id","send_name")
OPTIONAL_BINDING_FIELDS=("idle_id","idle_name","root_name","composer_name","composer_class")
def valid_binding(b):
    if not isinstance(b,dict):return False
    values={k:b.get(k,"") for k in BINDING_FIELDS+OPTIONAL_BINDING_FIELDS}
    if not all(isinstance(v,str) and len(v.strip())<=500 for v in values.values()):return False
    v={k:x.strip() for k,x in values.items()}
    # Exact per-conversation header ID is mandatory; dynamic header names may vary.
    if not(v["title"] and v["header_id"] and v["send_name"]):return False
    if not(v["composer_id"] or v["composer_name"]):return False
    # Name-only composer or send requires a verified document root.
    if (not v["composer_id"] or not v["send_id"] or not v["header_name"]) and not v["root_name"]:return False
    if v["idle_id"] and not v["idle_name"]:return False
    if v["idle_name"] and not v["idle_id"] and not v["root_name"]:return False
    return True
def clean_binding(b):
    return {k:b.get(k,"").strip() for k in BINDING_FIELDS+OPTIONAL_BINDING_FIELDS}

class App:
    def __init__(self,preview=False,config_path=None,legacy_config_path=None):
        self.api=None;self.lock=threading.RLock();self.key=secrets.token_urlsafe(32)
        self.preview=preview;self.open=False;self.bindings={};self.auto=False
        self.direct_mailbox=False;self.reply_secret=secrets.token_bytes(32);self.edge_receipt=None
        self.edge=BrowserRelay();self.edge_port=0;self.edge_origin=None;self.edge_last=0;self.dsh_auto=False
        self.last_state=None;self.cancel=threading.Event();self.guard=None
        self.credential_target="";self.setup_notice="";self.settings_error=""
        local=os.environ.get("LOCALAPPDATA") if sys.platform=="win32" and not preview else None
        # Public build uses independent local settings; no automatic private-build migration.
        self.config_path=pathlib.Path(config_path) if config_path else (
            pathlib.Path(local)/"ThreePartyChatroomV241"/"settings.json" if local else None)
        self.legacy_config_path=pathlib.Path(legacy_config_path) if legacy_config_path else None
        self.require_settings=(sys.platform=="win32" and not preview)
        self.settings_load_failed=False
        self.dispatcher=TurnDispatch()
        if self.config_path:
            source=self.config_path
            try:
                if not source.exists() and self.legacy_config_path and self.legacy_config_path.exists():source=self.legacy_config_path
                if source.exists():
                    settings=json.loads(source.read_text(encoding="utf-8-sig"))
                    if not isinstance(settings,dict):raise ValueError("invalid config")
                    self.credential_target=settings.get("credential_target","")
                    self.bindings=settings.get("bindings",{})
                    self.auto=bool(settings.get("auto")) and all(valid_binding(self.bindings.get(p,{})) for p in PEOPLE)
                    self.dsh_auto=source==self.config_path and bool(settings.get("dsh_auto")) and valid_binding(self.bindings.get("DSH",{}))
                    if source!=self.config_path:self.auto=False
                    self.dispatcher.known={tuple(x):True for x in settings.get("attempts",[]) if isinstance(x,list) and len(x)==3 and isinstance(x[0],str) and type(x[1]) is int and x[2] in PEOPLE}
                    self.dispatcher.manual={tuple(x) for x in settings.get("manual_slots",[]) if isinstance(x,list) and len(x)==3 and isinstance(x[0],str) and type(x[1]) is int and x[2] in PEOPLE}
            except (OSError,ValueError,TypeError,AttributeError):
                self.auto=False;self.dsh_auto=False;self.bindings={};self.credential_target=""
                self.settings_load_failed=True
                self.settings_error="旧设置无法安全读取；自动接入暂停，避免忘记已发送的轮次"
    def save_settings(self):
        if self.settings_load_failed:
            raise SettingsWriteError("旧设置无法读取，需先核对原会话")
        if not self.config_path:
            if self.require_settings:
                self.settings_error="本地设置目录不可用；未发送"
                raise SettingsWriteError("缺少本地设置目录")
            return
        payload={"credential_target":self.credential_target,"bindings":self.bindings,"auto":self.auto,"dsh_auto":self.dsh_auto,
                 "attempts":[list(k) for k in list(self.dispatcher.known)[-160:]],
                 "manual_slots":[list(k) for k in sorted(self.dispatcher.manual)[-160:]]}
        try:write_settings(self.config_path,payload)
        except SettingsWriteError as e:
            self.settings_error=str(e)
            raise
        self.settings_error=""
    def connect(self,target="",token=""):
        if self.dispatcher.active is not None:raise MailError("接入正在进行，请先停止并等待。")
        new=Repo(credential_read(target) if target else token);new.verify();read_data(new)
        self.api=new;self.open=True;self.dispatcher.disarm();self.cancel.clear();self.edge_receipt=None;self.reply_secret=secrets.token_bytes(32)
        self.credential_target=target;self.setup_notice=""
        try:self.save_settings()
        except SettingsWriteError as e:self.settings_error=str(e)
    def restore_connection(self):
        if self.preview or not self.credential_target:return
        try:self.connect(self.credential_target)
        except Exception:self.setup_notice="保存的凭据无法连接；请在设置中重新连接。"
    def auto_for(self,who,key=None):
        if key in self.dispatcher.manual:return False
        if who=="GPT" and self.edge.enabled:return True
        if who=="DSH" and self.dsh_auto:return True
        return self.auto and who in PEOPLE
    def edge_permitted(self,k):
        with self.lock:
            if self.preview or not self.api or not self.open or self.cancel.is_set() or not self.edge.enabled or self.dispatcher.armed!=k[0] or self.dispatcher.active!=k:
                return False
            latest=read_data(self.api)[0]
            return turn_key(latest)==k and self.api.get("STOP",missing=True) is None and json.loads(self.api.get("SESSION.json")["text"])["session_id"]==k[0] and not self.cancel.is_set()
    def edge_wait(self,nonce):
        while True:
            result=self.edge.take_result_info(nonce)
            if result:
                kind,reason=result
                messages={"DRAFT":"原会话有未发送草稿", "GENERATING":"原会话仍在生成",
                          "IDLE_MISSING":"未找到空闲标志（听写按钮）", "IDLE_AMBIGUOUS":"空闲标志不唯一",
                          "EDITOR_MISSING":"找不到原会话输入框","EDITOR_AMBIGUOUS":"原会话输入框不唯一",
                          "TAB_CHANGED":"原会话标签已改变","FOCUS":"不能确认输入框焦点",
                          "RELAY_OFFLINE":"Edge 接入页未领取指令，请检查连接",
                          "RELAY_TIMEOUT":"接入超时，发送结果未确认"}
                return {"kind":kind,"message":messages.get(reason,"")}
            if self.cancel.is_set():self.edge.cancel()
            time.sleep(.1)
    def instruction_for(self,state,key):
        return turn_instruction(state,key) if self.direct_mailbox else local_instruction(state,key,self.reply_secret)
    def local_return(self,key,text):
        self.assert_live()
        if self.direct_mailbox or not self.open or self.cancel.is_set() or self.dispatcher.armed!=key[0] or self.dispatcher.active is not None:
            raise MailError("本轮没有授权本地回信，或投递仍在进行。")
        # Called only under the local UI/extension authorization and app lock.
        path=commit_reply(self.api,key,text,self.reply_secret,self.cancel.is_set)
        self.edge_receipt=None
        self.dispatcher.status[key[2]]=f"第 {key[1]} 轮回信已真实写入信箱"
        return path
    def edge_return(self,nonce,text):
        # The paired extension may return only its own, already-sent job.
        receipt=self.edge_receipt
        if not receipt or receipt[0]!=nonce or time.monotonic()>receipt[2] or not self.edge.enabled:
            raise MailError("没有有效的本次 Edge 回信授权。")
        key=receipt[1]
        # Consume once before attempting a write; unclear results require owner review.
        self.edge_receipt=None
        self.local_return(key,text)
        return True
    def state(self):
        if self.preview:
            return {"connected":False,"preview":True,"open":True,"phase":"idle","expected":None,"session":None,
                    "messages":[{"speaker":"用户","body":"我们试着把共同创作分成几个小任务吧。","timestamp":"2026-01-01T10:00:00+08:00","session_id":"demo","path":"demo1"},
                    {"speaker":"DSH","body":"好呀，我负责本地测试和素材整理。","timestamp":"2026-01-01T10:00:01+08:00","session_id":"demo","path":"demo2"},
                    {"speaker":"GPT","body":"我来设计方案，咱们把进度和成果放在工作区。","timestamp":"2026-01-01T10:00:02+08:00","session_id":"demo","path":"demo3"}],
                    "shared":[{"path":"shared/files/示例创作方案.md","name":"示例创作方案.md"}],"tasks":[{"id":"demo","title":"共同创作方案","description":"示例任务，仅为界面预览","owner":"共同","status":"进行中","result":""}],"auto":False,"bridge_status":{}}
        s=read_data(self.api)[0] if self.api else {"phase":"idle","expected":None,"session":None,"messages":[],"shared":[],"tasks":[],"stop":False}
        if self.api:
            self.last_state=s;self.maybe_dispatch(s)
        k=turn_key(s)
        packet=""
        if k and self.open and not self.cancel.is_set() and not self.auto_for(k[2],k) and self.dispatcher.active is None and k not in self.dispatcher.known:
            try:packet=self.instruction_for(s,k)
            except MailError as e:self.dispatcher.status[k[2]]=str(e)
        return s|{"direct_mailbox":self.direct_mailbox,"reply_available":bool(k and not self.direct_mailbox and self.open and not self.cancel.is_set() and self.dispatcher.armed==k[0] and self.dispatcher.active is None),"connected":self.api is not None,"open":self.open,"preview":False,"auto":self.auto_for(s.get("expected"),turn_key(s)),
                  "slot_id":turn_key(s),"manual_switch_available":self.open and self.auto_for(s.get("expected"),turn_key(s)) and self.dispatcher.can_switch_manual(s),
                  "edge_paired":self.edge.enabled,"edge_live":self.edge.enabled and time.monotonic()-self.edge_last<15,"dsh_auto":self.dsh_auto or self.auto,
                  "bridge_status":dict(self.dispatcher.status),"bindings":self.bindings,"settings_error":self.settings_error,
                  "credential_target":self.credential_target,"setup_notice":self.setup_notice,
                  "armed":bool(self.dispatcher.armed),"dispatching":self.dispatcher.active is not None,
                  "retry_available":self.dispatcher.can_retry(s),
                  "manual_instruction":packet}
    def assert_live(self):
        if self.preview:raise MailError("此处是离线演示，不发送真实消息。")
        if self.api is None:raise MailError("请先连接私人信箱。")
    def bridge(self,binding,mode,instruction="",guard=""):
        if sys.platform!="win32":raise MailError("自动接入需在 Windows 上验证。")
        if not valid_binding(binding):raise MailError("请先配对准确的原会话窗口与控件。")
        data={"mode":mode,"binding":clean_binding(binding),"text":instruction,"guard":guard}
        try:
            # Use the exact bundled UIA adapter, never user-supplied commands.
            # The fixed command-loading route keeps the request independent of the script.
            # No policy changes, elevation, or command interpolation.
            source=(ROOT/"bridge.ps1").read_text(encoding="utf-8-sig")
            encoded=base64.b64encode(source.encode("utf-16le")).decode("ascii")
            if len(encoded)>32700:return {"kind":"failed","message":"窗口适配器超过 Windows 命令长度限制；未发送"}
            p=subprocess.run(["powershell.exe","-NoProfile","-NonInteractive","-STA","-EncodedCommand",encoded],
                input=json.dumps(data,ensure_ascii=True).encode("ascii"),stdout=subprocess.PIPE,stderr=subprocess.PIPE,
                timeout=20,creationflags=getattr(subprocess,"CREATE_NO_WINDOW",0))
            if p.returncode:
                err=p.stderr.decode("utf-8",errors="replace").lower()
                if "running scripts is disabled" in err or "pssecurityexception" in err or "execution policy" in err:
                    return {"kind":"uncertain" if mode=="send" else "failed","message":"Windows 策略拒绝窗口适配器；不会更改策略，请核对原会话"}
                return {"kind":"uncertain" if mode=="send" else "failed","message":"窗口适配器退出异常（代码 "+str(p.returncode)+"）；请核对原会话"}
            r=json.loads(p.stdout.decode("utf-8-sig"))
            if not isinstance(r,dict) or r.get("kind") not in ("sent","ready","busy","failed","uncertain","canceled"):
                raise ValueError("unknown bridge response")
            translations={"ready":"控件验证通过，未发送","sent":"窗口已接受发送，等待真实回复",
                "busy":"原会话未就绪，未发送","failed":"窗口或控件不唯一、不可用或已有草稿；接入失败，未发送",
                "uncertain":"草稿或发送结果不确定，请检查原会话；不会自动重发","canceled":"停止请求已收到，未发送"}
            diagnostics={
                "FOCUS":"无法确认 DSH 窗口置前或输入框焦点，未粘贴；请保持 DSH 窗口可见并松开键盘按键",
                "NOT_IDLE":"DSH 会话已不空闲或存在草稿，未粘贴",
                "CLIPBOARD":"无法安全访问剪贴板，未自动发送",
                "CLIPBOARD_CHANGED":"剪贴板内容已变化，未自动发送",
                "CLIPBOARD_RESTORE":"剪贴板恢复失败，草稿可能保留；未发送，请检查",
                "BEFORE_PASTE":"粘贴前焦点、草稿或授权已变化，未发送",
                "PASTE_VERIFY":"DSH 粘贴后未能读回相同文字，未点击发送；请检查输入框",
                "STOP_AFTER_PASTE":"收到停止请求，可能留有草稿；未点击发送",
                "FOCUS_AFTER_PASTE":"粘贴后窗口或焦点发生变化，未点击发送",
                "SEND_NOT_READY":"DSH 草稿已读回，但发送键未唯一就绪；未点击发送",
                "SEND_VERIFY":"发送前复核未通过；未点击发送",
                "INVOKE":"DSH 发送按钮调用异常；发送结果不确定，勿重复发送",
                "SEND_UNCONFIRMED":"DSH 已调用发送键一次，但未确认提交；勿重复发送",
                "SENT":"已观察到生成或输入框清空，等待信箱真实回信"
            }
            return {"kind":r["kind"],"message":diagnostics.get(r.get("code"),translations[r["kind"]])}
        except Exception:
            return {"kind":"uncertain" if mode=="send" else "failed","message":"窗口操作结果未确认，请在原会话检查；不会自动重发"}
    def cancel_dispatch(self):
        self.cancel.set()
        self.edge_receipt=None
        self.edge.cancel()
        # Removing the one-use permit also prevents a pending PowerShell invocation.
        g=self.guard
        if g:
            try:pathlib.Path(g).unlink(missing_ok=True)
            except OSError:pass
    def maybe_dispatch(self,s):
        if self.cancel.is_set():return
        key=turn_key(s)
        if key and key[2]=="GPT" and self.auto_for(key[2],key) and self.edge.enabled and self.dispatcher.active is None and key not in self.dispatcher.known and time.monotonic()-self.edge_last>=15:
            self.dispatcher.decide(s,False,self.open)
            self.dispatcher.status[key[2]]="Edge 接入页未保持连接；请恢复接入页，或改为本轮手动"
            return
        k=self.dispatcher.decide(s,self.auto_for(s.get("expected"),key),self.open)
        if k:
            threading.Thread(target=self.dispatch,args=(k,),daemon=True).start()
    def dispatch(self,k):
        kind="failed";detail="";g=None;preflight_saved=False;exposed=False
        try:
            with self.lock:
                self.assert_live()
                if self.cancel.is_set() or not self.open or not self.auto_for(k[2],k) or self.dispatcher.armed!=k[0]:
                    kind="canceled";return
                latest=read_data(self.api)[0]
                if turn_key(latest)!=k or self.api.get("STOP",missing=True) is not None:
                    kind="canceled";return
                if json.loads(self.api.get("SESSION.json")["text"])["session_id"]!=k[0]:
                    kind="canceled";return
                use_edge=k[2]=="GPT" and self.edge.enabled
                b=dict(self.bindings.get(k[2],{}))
                if not use_edge and not valid_binding(b):raise MailError("原会话还没配对，请到设置中验证。")
                instruction=self.instruction_for(latest,k)
                self.edge_receipt=None
                # Mark possible delivery before exposing any instruction.
                self.dispatcher.mark_attempt(k)
                self.save_settings()
                preflight_saved=True
                if self.cancel.is_set():
                    kind="canceled";return
                if use_edge:
                    nonce=self.edge.submit(k,instruction)
                    exposed=True
                    if self.cancel.is_set():self.edge.cancel()
                else:
                    fd,g=tempfile.mkstemp(prefix="chatroom-permit-")
                    os.close(fd);self.guard=g
                    if self.cancel.is_set():
                        kind="canceled";return
            kind="uncertain"
            exposed=True
            r=self.edge_wait(nonce) if use_edge else self.bridge(b,"send",instruction,g)
            kind=r["kind"];detail=r.get("message","") or ({"failed":"网页接入失败，未确认发送；请核对原会话","uncertain":"网页接入结果未确认，查看原会话；不自动重发"}.get(kind,"") if use_edge else "")
        except SettingsWriteError as e:
            detail=str(e)+"；未递送本轮指令"
            self.settings_error=str(e)
        except MailError as e:detail=str(e)
        except Exception:detail="接入检查失败，请检查设置和网络"
        finally:
            if g:
                try:pathlib.Path(g).unlink(missing_ok=True)
                except OSError:pass
            with self.lock:
                self.guard=None
                if kind=="sent" and use_edge and not self.direct_mailbox and not self.cancel.is_set():
                    self.edge_receipt=(nonce,k,time.monotonic()+300)
                self.dispatcher.finish(k,kind,detail)
                # If the preflight write failed, no instruction was exposed.
                # Never obscure the actual stage or override "not sent".
                if preflight_saved:
                    try:self.save_settings()
                    except SettingsWriteError as e:
                        self.settings_error=str(e)
                        old=self.dispatcher.status.get(k[2],"")
                        self.dispatcher.status[k[2]]=old+"；"+str(e)+("；已保留发送前标记，勿重复发送" if exposed else "；本轮未递送")
                elif self.settings_error and not exposed:
                    self.dispatcher.status[k[2]]=self.settings_error+"；本轮未递送"

def serve(preview=False,port=0):
    app=App(preview)
    class Handler(BaseHTTPRequestHandler):
        def log_message(self,*a):pass
        def response(self,code,body,ctype="application/json; charset=utf-8",headers=None):
            if isinstance(body,dict):body=json.dumps(body,ensure_ascii=False).encode("utf-8")
            if isinstance(body,str):body=body.encode("utf-8")
            self.send_response(code);self.send_header("Content-Type",ctype);self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store");self.send_header("X-Content-Type-Options","nosniff")
            self.send_header("Referrer-Policy","no-referrer")
            self.send_header("Content-Security-Policy","default-src 'self'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; frame-ancestors 'none'; connect-src 'self'")
            for k,v in (headers or {}).items():self.send_header(k,v)
            self.end_headers();self.wfile.write(body)
        def allowed(self):
            from http.cookies import SimpleCookie
            cookie=SimpleCookie();cookie.load(self.headers.get("Cookie",""))
            name=f"chatroom_{self.server.server_port}"
            return self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}" and name in cookie and secrets.compare_digest(cookie[name].value,app.key)
        def do_GET(self):
            parsed=urllib.parse.urlsplit(self.path)
            if parsed.path=="/" and urllib.parse.parse_qs(parsed.query).get("key",[""])[0]==app.key and self.headers.get("Host")==f"127.0.0.1:{self.server.server_port}":
                return self.response(302,b"",headers={"Set-Cookie":f"chatroom_{self.server.server_port}="+app.key+"; HttpOnly; SameSite=Strict; Path=/","Location":"/"})
            if not self.allowed():return self.response(403,{"error":"访问未授权"})
            try:
                if parsed.path=="/":return self.response(200,(ROOT/"index.html").read_bytes(),"text/html; charset=utf-8")
                if parsed.path=="/api/state":
                    with app.lock:return self.response(200,app.state())
                if parsed.path=="/api/download":
                    path=urllib.parse.parse_qs(parsed.query).get("path",[""])[0]
                    with app.lock:
                        app.assert_live();raw=app.api.get_bytes(path)
                    name=urllib.parse.quote(path.rsplit("/",1)[-1])
                    return self.response(200,raw,"application/octet-stream",{"Content-Disposition":"attachment; filename*=UTF-8''"+name})
                return self.response(404,{"error":"未知页面"})
            except Exception as e:return self.response(400,{"error":str(e) if isinstance(e,MailError) else "读取失败，请检查网络或文件格式。"})
        def edge_cors(self):
            o=self.headers.get("Origin","")
            if self.headers.get("Host")!=f"127.0.0.1:{self.server.server_port}" or not re.fullmatch(r"chrome-extension://[a-p]{32}",o):
                return None
            return {"Access-Control-Allow-Origin":o,"Vary":"Origin","Access-Control-Allow-Methods":"POST, OPTIONS","Access-Control-Allow-Headers":"Content-Type"}
        def do_OPTIONS(self):
            cors=self.edge_cors()
            if cors and urllib.parse.urlsplit(self.path).path in ("/edge/pair","/edge/claim","/edge/permit","/edge/finish","/edge/reply","/edge/receipt"):
                return self.response(204,b"",headers=cors)
            return self.response(403,{"error":"访问未授权"})
        def edge_post(self,p):
            cors=self.edge_cors()
            if not cors or app.preview or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                return self.response(403,{"error":"访问未授权"})
            try:
                size=int(self.headers.get("Content-Length",0))
                if not 0<size<(320000 if p=="/edge/reply" else 8192):raise ValueError()
                d=json.loads(self.rfile.read(size))
                t,o,u=(d.get(k) for k in ("token","owner","url"))
                if not app.edge.authenticated(t):
                    return self.response(403,{"error":"配对码无效或聊天室已重启"},headers=cors)
                origin=self.headers.get("Origin")
                if p=="/edge/pair":
                    with app.lock:
                        app.assert_live()
                        if app.edge_origin not in (None,origin) or not app.edge.pair(t,o,u):raise ValueError()
                        app.edge_origin=origin;app.edge_last=time.monotonic()
                    return self.response(200,{"paired":True},headers=cors)
                # Authenticate both the extension origin and the exact paired conversation.
                if origin!=app.edge_origin or not app.edge._authorized(t,o,u):
                    return self.response(403,{"error":"原会话配对不匹配"},headers=cors)
                app.edge_last=time.monotonic()
                if p=="/edge/claim":
                    # Short local long-poll. No model wake here; only an armed GUI-created job.
                    job=None
                    for _ in range(20):
                        job=app.edge.claim(t,o,u)
                        if job is not None or not app.edge._authorized(t,o,u) or app.cancel.is_set():break
                        time.sleep(.20)
                    return self.response(200,{"job":job},headers=cors)
                if p=="/edge/permit":
                    ok=app.edge.permit(t,o,u,d.get("nonce"),app.edge_permitted)
                    return self.response(200,{"permit":ok},headers=cors)
                if p=="/edge/finish":
                    ok=app.edge.finish(t,o,u,d.get("nonce"),d.get("result"),d.get("reason",""))
                    return self.response(200,{"ok":ok},headers=cors)
                if p=="/edge/receipt":
                    with app.lock:
                        receipt=app.edge_receipt
                        ok=bool(receipt and receipt[0]==d.get("nonce") and time.monotonic()<receipt[2] and app.open and not app.cancel.is_set() and app.edge.enabled)
                        if ok:
                            ok=turn_key(read_data(app.api)[0])==receipt[1] and not app.cancel.is_set()
                    return self.response(200,{"permit":ok},headers=cors)
                if p=="/edge/reply":
                    with app.lock:
                        if app.dispatcher.active is not None:return self.response(200,{"pending":True},headers=cors)
                        app.edge_return(d.get("nonce"),d.get("text"))
                    return self.response(200,{"ok":True},headers=cors)
                return self.response(404,{"error":"未知接入操作"},headers=cors)
            except Exception as e:
                return self.response(400,{"error":str(e) if isinstance(e,MailError) else "接入未通过，未允许发送"},headers=cors)
        def do_POST(self):
            p=urllib.parse.urlsplit(self.path).path
            if p.startswith("/edge/"):return self.edge_post(p)
            if not self.allowed() or self.headers.get("Origin")!=f"http://127.0.0.1:{self.server.server_port}" or self.headers.get("Content-Type","").split(";")[0]!="application/json":
                return self.response(403,{"error":"访问未授权"})
            try:
                size=int(self.headers.get("Content-Length",0))
                if not 0<size<12*1024*1024:raise MailError("请求太大或无内容。")
                d=json.loads(self.rfile.read(size));p=urllib.parse.urlsplit(self.path).path
                if p=="/api/stop" and not app.preview and app.api is not None:app.cancel_dispatch()
                with app.lock:
                    if app.preview:raise MailError("此处是离线演示，不发消息。")
                    if p=="/api/connect":
                        app.connect(d.get("target","").strip(),d.get("token",""))
                        return self.response(200,app.state())
                    if p=="/api/exit":
                        if app.open or app.last_state and app.last_state.get("phase")=="talking":
                            raise MailError("先停止聊天室，再退出。")
                        threading.Thread(target=self.server.shutdown,daemon=True).start()
                        return self.response(200,{"ok":True})
                    app.assert_live()
                    if p=="/api/open":
                        app.open=True;app.cancel.clear()
                    elif p=="/api/send":
                        if not app.open or app.cancel.is_set():raise MailError("请先打开聊天室。")
                        s,new,path=send_host(app.api,d.get("body",""),d.get("first","DSH"))
                        if not app.cancel.is_set():app.dispatcher.arm(s["session"]["session_id"])
                        if not app.auto_for(s.get("expected"),turn_key(s)):
                            app.dispatcher.status[s.get("expected")]="此成员未启用自动接入；请手动接话"
                    elif p=="/api/stop":
                        app.open=False;app.dispatcher.disarm();stop_room(app.api)
                    elif p=="/api/mode":
                        latest=read_data(app.api)[0]
                        if app.dispatcher.active is not None or latest["phase"] in ("talking","waiting_host") or not isinstance(d.get("direct"),bool):
                            raise MailError("请先停止旧话题，再切换信箱模式。")
                        if d["direct"] and d.get("confirmed") is not True:
                            raise MailError("必须确认两位当前会话都具有真实信箱读写权限。")
                        app.direct_mailbox=d["direct"];app.edge_receipt=None
                    elif p=="/api/local-reply":
                        key=turn_key(read_data(app.api)[0])
                        if not key or d.get("slot_id")!=list(key) or d.get("confirmed") is not True:
                            raise MailError("当前回复槽位已改变或未确认。")
                        app.local_return(key,d.get("text"))
                    elif p=="/api/retry":
                        latest=read_data(app.api)[0]
                        if not d.get("confirmed") or not app.auto_for(latest.get("expected"),turn_key(latest)) or not app.open or app.cancel.is_set():
                            raise MailError("请先确认原会话没有仍在处理的指令，并开启自动接入。")
                        app.edge_receipt=None;app.reply_secret=secrets.token_bytes(32)
                        try:app.dispatcher.retry(latest)
                        except ValueError as e:raise MailError(str(e))
                        app.save_settings()
                    elif p=="/api/manual-slot":
                        latest=read_data(app.api)[0];key=turn_key(latest)
                        if not d.get("confirmed") or not key or d.get("slot_id")!=list(key) or not app.open or app.cancel.is_set() or not app.auto_for(key[2],key):
                            raise MailError("待接话轮次已变化或未确认，请刷新。")
                        before=(dict(app.dispatcher.known),dict(app.dispatcher.records),set(app.dispatcher.manual),dict(app.dispatcher.status))
                        try:
                            app.edge_receipt=None
                            app.dispatcher.switch_manual(latest)
                            app.save_settings()
                        except Exception:
                            app.dispatcher.known,app.dispatcher.records,app.dispatcher.manual,app.dispatcher.status=before
                            raise
                    elif p=="/api/manual-reset":
                        latest=read_data(app.api)[0]
                        if not d.get("confirmed") or app.auto_for(latest.get("expected"),turn_key(latest)) or app.dispatcher.active is not None or not app.dispatcher.can_retry(latest):raise MailError("无可确认的待接话槽位。")
                        app.edge_receipt=None;app.reply_secret=secrets.token_bytes(32)
                        app.dispatcher.retry(latest);app.save_settings()
                    elif p=="/api/task":
                        create_task(app.api,d.get("title",""),d.get("description",""),d.get("owner","共同"))
                    elif p=="/api/task-update":
                        update_task(app.api,d.get("id",""),d.get("status",""),d.get("result",""),d.get("sha",""))
                    elif p=="/api/upload":
                        name=d.get("name","")
                        if not valid_name(name):raise MailError("文件名无效。")
                        raw=base64.b64decode(d.get("base64",""),validate=True)
                        app.api.put_bytes("shared/files/"+name,raw)
                    elif p=="/api/settings-check":
                        if app.dispatcher.active is not None:raise MailError("请先等待本轮接入结束。")
                        app.save_settings()
                    elif p=="/api/edge-code":
                        if app.dispatcher.active is not None:raise MailError("等待当前接入完成，再配对。")
                        if app.edge.enabled:raise MailError("已有 Edge 配对；如需更换，先解除。")
                        return self.response(200,{"code":str(app.edge_port)+":"+app.edge.token})
                    elif p=="/api/edge-unpair":
                        if app.dispatcher.active is not None:raise MailError("先停止或等待当前接入结束。")
                        app.edge.rearm_pairing();app.edge_origin=None;app.edge_last=0;app.edge_receipt=None
                    elif p=="/api/native-dsh":
                        if app.dispatcher.active is not None:raise MailError("请先等待当前接入完成。")
                        app.dsh_auto=False
                        if d.get("enable"):
                            b=d.get("binding",{})
                            if not valid_binding(b):raise MailError("DSH控件配对不完整。")
                            r=app.bridge(b,"probe")
                            if r["kind"]!="ready":raise MailError("DSH："+r.get("message","未就绪"))
                            app.bindings["DSH"]=clean_binding(b);app.dsh_auto=True
                        else:app.auto=False
                        app.save_settings()
                    elif p=="/api/bridge":
                        x=d.get("bindings",{})
                        if app.dispatcher.active is not None:raise MailError("接入正在进行，请等待或先停止。")
                        app.auto=False;app.save_settings()
                        if d.get("enable"):
                            if not all(valid_binding(x.get(who,{})) for who in PEOPLE):
                                raise MailError("请填写两边的精确窗口和控件标识。")
                            if x[PEOPLE[0]]==x[PEOPLE[1]]:raise MailError("两边不能指向同一组控件。")
                            for who in PEOPLE:
                                r=app.bridge(x[who],"probe")
                                if r["kind"]!="ready":raise MailError(who+"："+r.get("message","窗口未就绪"))
                            app.bindings={who:clean_binding(x[who]) for who in PEOPLE};app.auto=True
                            app.dispatcher.status={who:"配对验证通过；发言后按轮次接入" for who in PEOPLE}
                        else:
                            app.dispatcher.disarm()
                            app.dispatcher.status={who:"自动接入关闭" for who in PEOPLE}
                        app.save_settings()
                    else:return self.response(404,{"error":"未知操作"})
                    return self.response(200,app.state())
            except Exception as e:return self.response(400,{"error":str(e) if isinstance(e,(MailError,SettingsWriteError)) else "操作未完成；请先刷新核对，勿重复发送。"})
    server=ThreadingHTTPServer(("127.0.0.1",port),Handler)
    app.edge_port=server.server_port
    return server,app,f"http://127.0.0.1:{server.server_port}/?key={app.key}"

def launch():
    parser=argparse.ArgumentParser();parser.add_argument("--preview",action="store_true");parser.add_argument("--server-only",action="store_true");parser.add_argument("--port",type=int,default=0);args=parser.parse_args()
    server,app,url=serve(args.preview,args.port)
    if not args.server_only:app.restore_connection()
    if args.server_only:
        print(url,flush=True);server.serve_forever();return
    # Packaged Windows uses a real desktop WebView2 window when pywebview is included.
    try:
        import webview
        thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
        webview.create_window("三方聊天室 V2.4.1",url,width=1200,height=800,min_size=(750,550),text_select=True)
        webview.start(gui="edgechromium" if sys.platform=="win32" else None)
        app.cancel_dispatch();app.dispatcher.disarm();server.shutdown();server.server_close()
    except ImportError:
        # Standard-library fallback for testing without installing dependencies.
        if sys.platform=="win32":
            edge=pathlib.Path(os.environ.get("ProgramFiles(x86)","C:/Program Files (x86)"))/"Microsoft/Edge/Application/msedge.exe"
            if edge.exists():subprocess.Popen([str(edge),"--app="+url])
            else:webbrowser.open(url)
        else:webbrowser.open(url)
        server.serve_forever()

if __name__=="__main__":launch()
