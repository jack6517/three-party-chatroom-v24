"""V2.2: host-led dispatch. No service, timer, or model API."""
import time
from core import current, PEOPLE

ACK_TIMEOUT = 60
READY_TIMEOUT = 30
RETRY_DELAY = 4

def turn_key(state):
    """One expected response slot in the owner-authorized pair."""
    if state.get("stop") or state.get("phase") != "talking" or state.get("expected") not in PEOPLE:
        return None
    s = state.get("session")
    if not s or s.get("version") != 3:
        return None
    return (s["session_id"], 1 + sum(m["speaker"] in PEOPLE for m in current(state)), state["expected"])

def turn_instruction(state, key):
    sid, turn, person = key
    r=state["round"]
    slot=r["replies"]+1
    expected_next=r["second"] if slot==1 else "host"
    repo=state.get("mailbox_repo") or "<用户指定的私人信箱>"
    return (f"三方聊天室 V2.2｜当前原会话。只用 {repo}；先读 CHATROOM_V22.md、SESSION.json，检查 STOP，严格遵循协议。\n"
        f"授权：session_id={sid}；第{r['index']}回合；{person} 回复本回合第 {slot}/2 条；turn={turn}；seen_host_seq={r['host_seq']}；next={expected_next}；status=reply。\n"
        "只读本话题及获准共享文件；读用户发言，第二位承接首位回复。写前复核 STOP、会话、最新用户编号及唯一空槽；不符即退出。只追加一条后等待用户，不重复、不后台。")

class TurnDispatch:
    """One outstanding delivery per session/turn. Only drive on explicit host-armed GUI activity."""
    def __init__(self, clock=time.monotonic, known=None):
        self.clock=clock
        self.known=dict(known or {})
        self.manual=set()
        self.armed=None
        self.active=None
        self.records={}
        self.status={}
    def arm(self,sid):
        if self.armed!=sid:
            self.armed=sid
            self.status={}
    def disarm(self):
        self.armed=None
    def decide(self,state,enabled,opened):
        if not opened or self.armed is None:
            return None
        s=state.get("session")
        if not s or s["session_id"]!=self.armed or state.get("stop"):
            self.disarm()
            return None
        k=turn_key(state)
        # A committed AI message is the only confirmed acknowledgement.
        for old, record in list(self.records.items()):
            if old[0]==self.armed and (k is None or old[1]<k[1]) and any(
                m["speaker"]==old[2] and str(m.get("turn"))==str(old[1]) for m in current(state)):
                if record["phase"]!="ack":
                    record["phase"]="ack"
                    self.status[old[2]]=f"第 {old[1]} 轮回复已收到"
                    if "sent_at" in record:
                        setup=max(0,record["sent_at"]-record["start"])
                        wait=max(0,self.clock()-record["sent_at"])
                        self.status[old[2]]+=f"（接入 {setup:.1f} 秒，等待回信 {wait:.1f} 秒）"
        if not k or not enabled or k in self.manual or self.active is not None:
            return None
        r=self.records.get(k)
        t=self.clock()
        if r is None:
            if k in self.known:
                self.status[k[2]]=f"第 {k[1]} 轮此前已尝试发送，避免重复；请核对原会话"
                return None
            r=self.records[k]={"phase":"ready","start":t,"next_at":t}
        if r["phase"]=="sent":
            if t-r["sent_at"]>=ACK_TIMEOUT:
                r["phase"]="timeout"
                self.status[k[2]]="60 秒未收到回复；请查看原会话是否仍在处理，不会重复发送"
            return None
        if r["phase"]=="busy" and t-r["start"]>=READY_TIMEOUT:
            r["phase"]="failed"
            self.status[k[2]]="30 秒未就绪："+r.get("detail","原会话暂不可用")+"；可重试或改为本轮手动"
            return None
        if r["phase"] not in ("ready","busy") or t<r["next_at"]:
            return None
        self.active=k
        r["phase"]="checking"
        self.status[k[2]]=f"第 {k[1]} 轮：检查原会话"
        return k
    def mark_attempt(self,k):
        self.known[k]=True
    def finish(self,k,kind,detail=""):
        r=self.records[k]
        if self.active==k:self.active=None
        if kind=="sent":
            self.mark_attempt(k);r.update(phase="sent",sent_at=self.clock())
            msg=f"第 {k[1]} 轮：指令已提交窗口，等待实际回复"
        elif kind=="busy":
            self.known.pop(k,None);r.update(phase="busy",next_at=self.clock()+RETRY_DELAY,detail=detail or "原会话暂不可用")
            msg=r["detail"]+"；稍后再检查（尚未发送）"
        elif kind=="canceled":
            self.known.pop(k,None);r.update(phase="failed")
            msg="未发送：已停止或轮次改变"
        else:
            r.update(phase="failed")
            # Unknown delivery must never trigger an automatic resend.
            if kind=="uncertain":self.mark_attempt(k)
            else:self.known.pop(k,None)
            msg=detail or "接入失败，请核对原会话"
        self.status[k[2]]=msg
    def can_retry(self,state):
        k=turn_key(state)
        if not k or self.active is not None:return False
        r=self.records.get(k)
        return (r is None and k in self.known) or (r is not None and (r["phase"] in ("failed","timeout") or (r["phase"]=="sent" and self.clock()-r["sent_at"]>=ACK_TIMEOUT)))
    def can_switch_manual(self,state):
        k=turn_key(state)
        return bool(k and k not in self.manual and self.active is None and
                    (k not in self.known or self.can_retry(state)))
    def switch_manual(self,state):
        if not self.can_switch_manual(state):raise ValueError("当前接入尚未结束，不能切换手动")
        k=turn_key(state)
        self.manual.add(k)
        self.records.pop(k,None);self.known.pop(k,None)
        self.status[k[2]]="仅本轮手动接入；下一回合恢复原设置"
        return k
    def retry(self,state):
        if self.active is not None:raise ValueError("接入仍在进行")
        k=turn_key(state)
        if not k:raise ValueError("当前没有待接话轮次")
        if k in self.manual:raise ValueError("本轮已切换手动")
        self.records.pop(k,None);self.known.pop(k,None)
        self.arm(k[0])
