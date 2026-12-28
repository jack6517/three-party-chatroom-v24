"""V2.2 host-led mailbox and workboard. Wire protocol 3; no model inference."""
import base64, datetime, json, pathlib, re, urllib.parse, uuid
from mailbox_api import GitHub, MailError, now, HEAD, FOLDERS

MAX_SHARED = 8 * 1024 * 1024
TASK_STATES = ("待处理", "进行中", "待验收", "已完成", "受阻")
PEOPLE = ("DSH", "GPT")
MSG_RE = re.compile(r"^(to_dsh|to_gpt|from_host)/\d{4,}_\d{4}-\d{2}-\d{2}_.+\.md$")

def read_data(api):
    tree=api.tree()
    session=None
    if "SESSION.json" in tree:
        session=json.loads(api.cached("SESSION.json", tree["SESSION.json"]))
        if not isinstance(session,dict) or session.get("version") not in (1,2,3) or not isinstance(session.get("session_id"),str):
            raise MailError("未知的会话格式，停止写入。")
        if session.get("first_speaker") not in PEOPLE:
            raise MailError("会话参数异常，停止写入。")
        if session["version"]==3:
            if session.get("turn_policy")!="host_rounds" or session.get("replies_per_host")!=2 or session.get("initiator")!="host":
                raise MailError("主人回合协议参数不正确，停止写入。")
        elif type(session.get("max_ai_messages")) is not int or not 1<=session["max_ai_messages"]<=40:
            raise MailError("旧会话参数异常，停止写入。")
    messages=[]; tasks=[]; shared=[]
    for path,sha in tree.items():
        if MSG_RE.fullmatch(path):
            content=api.cached(path,sha)
            fields={}; body=content
            if content.startswith("---\n"):
                parts=content.split("\n---\n",1)
                if len(parts)==2:
                    for line in parts[0].splitlines()[1:]:
                        k,sep,v=line.partition(":")
                        if sep: fields[k.strip()]=v.strip()
                    body=parts[1].strip()
            folder,filename=path.split("/")
            messages.append(dict(path=path,speaker=FOLDERS[folder],seq=int(filename.split("_")[0]),
                session_id=fields.get("session_id",""),timestamp=fields.get("timestamp",filename.split("_")[1]),
                turn=fields.get("turn",""),seen_host_seq=fields.get("seen_host_seq",""),
                next=fields.get("next",""),status=fields.get("status","reply"),body=body))
        elif re.fullmatch(r"shared/tasks/[a-f0-9]{32}\.json",path):
            try:
                task=json.loads(api.cached(path,sha))
                if isinstance(task,dict) and task.get("id")==path.rsplit("/",1)[-1][:-5] and task.get("status") in TASK_STATES and task.get("owner") in (*PEOPLE,"用户","共同"):
                    tasks.append({k:task.get(k,"") for k in ("id","title","description","owner","status","result","updated_at")}|{"path":path,"sha":sha})
            except (ValueError,UnicodeError):
                pass
        elif path.startswith("shared/") and not path.startswith("shared/tasks/") and path!="shared/README.md":
            shared.append({"path":path,"name":path.rsplit("/",1)[-1],"sha":sha})
    messages.sort(key=lambda m:(m["timestamp"],{"DSH":0,"GPT":1,"用户":2}[m["speaker"]],m["path"]))
    tasks.sort(key=lambda t:t.get("updated_at",""),reverse=True)
    shared.sort(key=lambda f:f["path"])
    state={"mailbox_repo":getattr(api,"repo",None),"session":session,"messages":messages,"tasks":tasks,"shared":shared,"stop":"STOP" in tree}
    state["phase"],state["expected"]=phase(state)
    if session and session["version"]==3:
        state["round"]=host_round(state)[2]
    else:
        state["round"]=None
    state["upgrade_required"]=bool(session and session["version"]!=3 and not state["stop"] and state["phase"] not in ("idle","ended","limit"))
    return state,tree

def current(state):
    s=state["session"]
    return [m for m in state["messages"] if s and m["session_id"]==s["session_id"]]

def host_round(state):
    """Return phase, expected speaker, and progress from committed messages.
    The owner's message sequence, not any AI's next/status suggestion, owns the gate.
    A third AI response without a new host message is a conflict, never a new turn.
    """
    s=state["session"];rows=current(state)
    first=s["first_speaker"];second=next(p for p in PEOPLE if p!=first)
    hosts=sorted((m for m in rows if m["speaker"]=="用户"),key=lambda m:m["seq"])
    ai=[m for m in rows if m["speaker"] in PEOPLE]
    progress={"index":len(hosts),"host_seq":hosts[-1]["seq"] if hosts else None,
              "first":first,"second":second,"replies":0,"replied":[],"total":2,
              "policy_note":False}
    try:
        host_seqs=[h["seq"] for h in hosts]
        if len(host_seqs)!=len(set(host_seqs)):raise ValueError("duplicated host")
        ai.sort(key=lambda m:int(m["turn"]))
        if len(ai)>2*len(hosts) or (len(hosts)>0 and len(ai)<2*(len(hosts)-1)):
            raise ValueError("orphaned reply or host message bypassed the gate")
        for i,m in enumerate(ai):
            round_index=i//2
            slot=i%2
            if int(m["turn"])!=i+1 or int(m["seen_host_seq"])!=hosts[round_index]["seq"] or m["speaker"]!=(first,second)[slot]:
                raise ValueError("wrong round, order, duplicate speaker")
            if m["status"] not in ("reply","end") or m["next"] not in (*PEOPLE,"host","end"):
                raise ValueError("invalid envelope")
            # next/status may express a wish to continue or stop. Neither can override the owner.
            if round_index==len(hosts)-1:
                progress["replied"].append(m["speaker"])
                if m["next"]!=(second if slot==0 else "host") or m["status"]!="reply":
                    progress["policy_note"]=True
        progress["replies"]=len(progress["replied"])
    except (ValueError,TypeError,IndexError,KeyError):
        return "conflict",None,progress
    if state["stop"]:return "stopped",None,progress
    if not hosts:return "idle",None,progress
    n=progress["replies"]
    if n==2:return "waiting_host",None,progress
    return "talking",(first,second)[n],progress

def phase(state):
    if state.get("session") and state["session"].get("version")==3:
        p,who,_=host_round(state)
        return ("stopped",None) if state["stop"] else (p,who)
    if state["stop"]:return "stopped",None
    s=state["session"]
    if not s:return "idle",None
    rows=current(state)
    host=max((m["seq"] for m in rows if m["speaker"]=="用户"),default=0)
    ai=[m for m in rows if m["speaker"] in PEOPLE]
    try:
        ai.sort(key=lambda m:int(m["turn"]))
        seen=0; expected=s["first_speaker"]
        host_seqs={m["seq"] for m in rows if m["speaker"]=="用户"}
        previous=None
        for i,m in enumerate(ai,1):
            if int(m["turn"])!=i or m["status"] not in ("reply","end"):return "conflict",None
            if s["version"]==2:
                seq=int(m["seen_host_seq"])
                if m["next"] not in (*PEOPLE,"host","end") or seq not in host_seqs or seq<seen or m["speaker"]!=expected or m["next"]==m["speaker"]:
                    return "conflict",None
                if previous and (previous["status"]=="end" or previous["next"] in ("host","end")) and seq<=seen:
                    return "conflict",None
                expected=s["first_speaker"] if m["status"]=="end" or m["next"] in ("host","end") else m["next"]
                seen=seq;previous=m
    except(ValueError,TypeError):return "conflict",None
    if s["version"]==1:
        if any(m["status"]=="end" for m in ai) or len(ai)>=s["max_ai_messages"]:return "ended",None
        return "legacy",None
    if not host:return "idle",None
    if len(ai)>=s["max_ai_messages"]:return "limit",None
    if not ai:return "talking",s["first_speaker"]
    last=ai[-1]; unseen=host>int(last["seen_host_seq"])
    if last["status"]=="end" or last["next"]=="end":
        return ("talking",s["first_speaker"]) if unseen else ("ended",None)
    if last["next"]=="host":
        return ("talking",s["first_speaker"]) if unseen else ("waiting_host",None)
    return "talking",last["next"]

def write_host(api,tree,sid,body):
    seq=max([int(path.split("/")[1].split("_")[0]) for path in tree if path.startswith("from_host/") and MSG_RE.fullmatch(path)],default=0)+1
    path=f"from_host/{seq:04d}_{now().date()}_发言.md"
    raw=f"---\nsession_id: {sid}\ntimestamp: {now().isoformat(timespec='microseconds')}\nstatus: reply\n---\n\n{body}\n"
    api.put(path,raw)
    return path

def send_host(api,body,first="DSH"):
    body=body.strip()
    if not body or len(body)>6000:raise MailError("请输入 1～6000 字的消息。")
    if first not in PEOPLE:raise MailError("优先接话者设置无效。")
    state,tree=read_data(api)
    if state.get("upgrade_required"):raise MailError("当前是旧版话题；先停止旧版，再开始 V2.2 话题。")
    if state["phase"] in ("legacy","conflict"):raise MailError("轮次异常或旧版仍在运行，请先停止。")
    if state["phase"]=="talking":
        raise MailError("这一轮还没结束；可先写补充，等两位都回复后再发送，或点击停止。")
    new=state["phase"] in ("idle","stopped","ended","limit")
    if new:
        if "STOP" not in tree:api.put("STOP","Owner: switching topics.\n")
        stop=api.get("STOP")
        old=api.get("SESSION.json",missing=True)
        s={"version":3,"turn_policy":"host_rounds","replies_per_host":2,
           "session_id":now().strftime("%Y%m%d-%H%M%S-")+uuid.uuid4().hex[:8],
           "started_at":now().isoformat(timespec="seconds"),"first_speaker":first,"initiator":"host"}
        api.put("SESSION.json",json.dumps(s,ensure_ascii=False,indent=2)+"\n",old["sha"] if old else None)
        path=write_host(api,tree,s["session_id"],body)
        api.delete("STOP",stop["sha"])
    else:
        s=state["session"]
        if state["phase"]!="waiting_host" or s["version"]!=3:
            raise MailError("当前不能开启新回合，请刷新。")
        if api.get("STOP",missing=True) is not None:raise MailError("已停止，未发送。")
        # Refresh again immediately before adding a host round. Refuse external concurrent changes.
        fresh,tree2=read_data(api)
        if fresh["phase"]!="waiting_host" or fresh["session"]["session_id"]!=s["session_id"] or fresh["round"]["host_seq"]!=state["round"]["host_seq"]:
            raise MailError("话题或回合已改变，请刷新。")
        path=write_host(api,tree2,s["session_id"],body)
    return read_data(api)[0],new,path

def stop_room(api):
    if api.get("STOP",missing=True) is None:
        try:api.put("STOP","Owner stopped "+now().isoformat()+"\n")
        except MailError:
            if api.get("STOP",missing=True) is None:raise
    if api.get("STOP",missing=True) is None:raise MailError("尚未确认停止；请在原会话中停止。")
    return read_data(api)[0]

def create_task(api,title,description,owner):
    title=title.strip();description=description.strip()
    if not title or len(title)>120 or len(description)>5000 or owner not in (*PEOPLE,"用户","共同"):
        raise MailError("任务标题、说明或负责人不合适。")
    tid=uuid.uuid4().hex
    t=dict(id=tid,title=title,description=description,owner=owner,status="待处理",result="",updated_at=now().isoformat(),created_at=now().isoformat())
    api.put("shared/tasks/"+tid+".json",json.dumps(t,ensure_ascii=False,indent=2)+"\n")
    return read_data(api)[0]

def update_task(api,tid,status,result,expected_sha):
    if not re.fullmatch(r"[a-f0-9]{32}",tid) or status not in TASK_STATES or len(result)>5000:raise MailError("任务参数无效。")
    path="shared/tasks/"+tid+".json"
    r=api.get(path)
    if r["sha"]!=expected_sha:raise MailError("任务已有新版本，请刷新后再改。")
    t=json.loads(r["text"]);t.update(status=status,result=result,updated_at=now().isoformat())
    api.put(path,json.dumps(t,ensure_ascii=False,indent=2)+"\n",r["sha"])
    return read_data(api)[0]

def valid_name(name):
    return 0<len(name)<=180 and name not in (".","..") and not re.search(r'[\\/:*?"<>|\x00-\x1f]',name) and not name.endswith((".", " "))

class Repo(GitHub):
    def put_bytes(self,path,raw):
        if not path.startswith("shared/files/") or not valid_name(path.split("/")[-1]) or len(raw)>MAX_SHARED:raise MailError("文件名称无效或体积超过 8 MB。")
        if path in self.tree():raise MailError("共享文件已存在，请改名后再上传；不会覆盖原文件。")
        self.call("PUT","contents/"+urllib.parse.quote(path,safe="/"),{"message":"Share approved file","branch":"main","content":base64.b64encode(raw).decode()})
    def get_bytes(self,path):
        tree=self.tree()
        if path not in tree or not path.startswith("shared/") or path.startswith("shared/tasks/"):raise MailError("找不到获准共享的文件。")
        # Git blob API handles binary content; only the requested shared blob is retrieved.
        r=self.call("GET","git/blobs/"+tree[path])
        if r.get("encoding")!="base64":raise MailError("暂不支持此文件格式。")
        raw=base64.b64decode(r["content"])
        if len(raw)>MAX_SHARED:raise MailError("文件超过 8 MB 限制。")
        return raw
    def call(self, method,path,payload=None,missing=False):
        # Bigger responses are only needed for user-selected shared binary blobs.
        import urllib.request,urllib.error
        if not path.startswith("git/blobs/"):return super().call(method,path,payload,missing)
        if method!="GET" or not re.fullmatch(r"git/blobs/[0-9a-f]{40}",path):raise MailError("无效文件引用。")
        req=urllib.request.Request("https://api.github.com/repos/"+self.repo+"/"+path,headers={"Authorization":"Bearer "+self._token,"Accept":"application/vnd.github+json","X-GitHub-Api-Version":"2022-11-28","User-Agent":"ThreeParty/2"})
        try:
            with self._opener.open(req,timeout=20) as r:
                raw=r.read(MAX_SHARED*2+1024)
                return json.loads(raw.decode())
        except Exception:raise MailError("共享文件下载失败。") from None

