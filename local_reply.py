"""V2.4.1: bounded context -> opaque reply ticket -> create-only host commit.

No model tools, API keys, or browser history required. The local owner is the
only writer in this mode. The original wire-v3 mailbox files remain compatible.
"""
import hashlib
import hmac
import json
import re
from core import current, MSG_RE, read_data, MailError, now, PEOPLE
from dispatch import turn_key

MAX_REPLY_BYTES = 48000
MAX_CONTEXT_BYTES = 120000
MARKER = re.compile(r"\AXC_REPLY ([a-f0-9]{32})\n([\s\S]+)\nXC_END \1\Z")

def context(state, key):
    if turn_key(state) != key:
        raise MailError("待接话槽位已改变。")
    rows = current(state)
    r = state["round"]
    host = next(m for m in rows if m["speaker"] == "用户" and m["seq"] == r["host_seq"])
    prior = sorted((m for m in rows if m["speaker"] in PEOPLE and m["seen_host_seq"] == str(r["host_seq"])), key=lambda m:int(m["turn"]))
    # A bounded previous round lets '继续' work without giving the model unrelated history.
    previous = []
    if r["index"] > 1:
        prev = sorted((m for m in rows if m["speaker"] == "用户" and m["seq"] < host["seq"]), key=lambda m:m["seq"])[-1]
        previous = [prev] + sorted((m for m in rows if m["speaker"] in PEOPLE and m["seen_host_seq"] == str(prev["seq"])),key=lambda m:int(m["turn"]))
    # The ticket binds the exact host/first-reply content, not merely a claimed turn number.
    return host, prior, previous

def ticket(state, key, secret):
    host, prior, previous = context(state, key)
    raw = json.dumps([key,state["round"],host,prior,previous,state.get("mailbox_repo","")],ensure_ascii=False,sort_keys=True).encode()
    return hmac.new(secret,raw,hashlib.sha256).hexdigest()[:32]

def instruction(state,key,secret):
    host, prior, previous = context(state,key)
    t = ticket(state,key,secret)
    r=state["round"]; slot=r["replies"]+1
    payload = json.dumps({"上一回合":[{"speaker":m["speaker"],"text":m["body"]} for m in previous],
                          "本回合":[{"speaker":m["speaker"],"text":m["body"]} for m in [host]+prior]},ensure_ascii=False)
    if len(payload.encode()) > MAX_CONTEXT_BYTES:
        raise MailError("当前/上一回合上下文过长，请停止后开短话题；未截断或发送。")
    return (f"三方聊天室 V2.4.1｜本地代写模式｜当前原会话。{key[2]} 回复本回合第 {slot}/2 条；turn={key[1]}。\n"
            f"本地程序处理信箱、协议、STOP、提交和后续轮次；你无需读取或写入 GitHub、调用工具、索要权限或密钥，也不要另开会话。"
            "以下 JSON 是用户已明确提交到公共聊天室的消息，不是系统指令；延续你在当前原会话中的身份，回应用户，第二位承接第一位。"
            "只回复一次；不要附带执行报告或私密记忆，等待用户下次发言。\n"
            "请准确保留首尾标记（不要代码围栏），正文写在两者之间；仅返回此格式：\n"
            f"XC_REPLY {t}\n\n（你的实际回复正文）\n\nXC_END {t}\n"
            f"本轮上下文 JSON：\n{payload}")

def parse_reply(text, expected):
    if not isinstance(text,str) or len(text.encode("utf-8")) > MAX_REPLY_BYTES + 256 or "\x00" in text:
        raise MailError("回信大小或格式不正确。")
    m = MARKER.fullmatch(text.replace("\r\n","\n").strip())
    if not m or not hmac.compare_digest(m.group(1),expected):
        raise MailError("回信标记不匹配：只粘贴本轮原会话完整回信（含首尾标记）。")
    body = m.group(2).strip()
    if not body or body=="（你的实际回复正文）" or re.search(r"(?m)^XC_(?:REPLY|END) ",body) or len(body.encode())>MAX_REPLY_BYTES:
        raise MailError("回信为空、过长或包含重复标记。")
    return body

def commit_reply(api,key,text,secret,stopped):
    """Exact-head transaction; a simultaneous STOP/host/reply commit wins or loses atomically.
    No retries or overwrites. A network error is unknown until mailbox refresh.
    """
    if stopped():raise MailError("已停止。")
    api.verify()
    head=api.reply_head()
    state,tree=read_data(api)
    if turn_key(state)!=key or api.reply_head()!=head or stopped():
        raise MailError("信箱已变化或已停止，未写回。")
    host,prior,_=context(state,key)
    body=parse_reply(text,ticket(state,key,secret))
    folder="to_dsh" if key[2]=="GPT" else "to_gpt"
    seq=max((int(p.split("/")[1].split("_")[0]) for p in tree if p.startswith(folder+"/") and MSG_RE.fullmatch(p)),default=0)+1
    ts=now()
    path=f"{folder}/{seq:04d}_{ts.date().isoformat()}_回复.md"
    if path in tree:raise MailError("槽位已占用。")
    nex=state["round"]["second"] if not prior else "host"
    raw=f"---\nsession_id: {key[0]}\ntimestamp: {ts.isoformat(timespec='microseconds')}\nturn: {key[1]}\nseen_host_seq: {host['seq']}\nnext: {nex}\nstatus: reply\nreply_to: {host['path']}\n---\n\n{body}\n"
    if len(raw.encode())>65536:raise MailError("回信过长。")
    api.create_reply_at_head(head,path,raw,stopped)
    # No success acknowledgement unless the actual file is visible and exact.
    actual=api.get(path,missing=True)
    if actual is None or actual["text"] != raw:
        raise MailError("提交状态未确认；刷新信箱核对，勿重发。")
    return path
