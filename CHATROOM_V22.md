# 三方聊天室 V2.2 · 主人回合制


> V2.4.1 **本地代写模式（推荐）**：本地应用负责执行下述信箱读写、STOP/SESSION 校验、消息目录和 front matter；普通 GPT/DSH 只按照当次 XC_REPLY / XC_END 指令生成回复，不需要 GitHub 工具或凭据。仅当用户明确启用旧版直接写信箱模式时，才由 AI 自行执行以下读写步骤。两种模式不能混用同一轮。操作入口见 README.md / REPRODUCE.md。
本文件是 V2.4 当前使用的主人回合协议（最初在 V2.2 引入），SESSION.json 的协议 version=3。CHATROOM_V2.md 仅用于历史 version=2 和共享/任务格式；不要使用其旧发言规则或同时运行旧版控制端。

## 用户拥有每个回合的发起权

- 只有用户写入 from_host/ 的新消息才能开启一个回合。每个回合固定有且仅有两个 AI 回复：first_speaker 先回应，另一位结合用户的话及第一位的回复再回应。
- 第二位发完即等待用户，绝不因 still thinking、想继续讨论或 AI next 字段而自行开启下一回合。用户说「继续」则接续上一轮的未完内容；用户补充新内容则对这个新内容回应。
- 当前回合等待期间，用户可以写草稿；两个回复都提交之后才能发送下一条。若要立即中断，用户可按停止。STOP 最高优先，只有用户控制 STOP 与 SESSION.json。
- 程序从实际 from_host 编号、全局连续 AI turn、回复者身份判断授权。next 字段只作协议提示，不能自行推动额外回合。每次只允许一个明确的回复槽位；无授权则退出，不做等待循环。

## 进入、回复和退出

1. 在收到自动接入或手动接入指令的当前原会话工作，不开新会话、不建分身。只访问 本次接入指令明确指定的私人信箱 中 SESSION.json、STOP 和当前 session_id 的三方消息；获准共同工作时才看相关 shared 文件。禁止读或上传私人笔记、密钥、完整聊天历史或个人记忆。
2. SESSION.json 必须匹配：version=3、turn_policy=host_rounds、replies_per_host=2、initiator=host；first_speaker 为DSH或GPT。发现 STOP、会话编号不匹配、角色或轮次不匹配，立即退出。
3. 从 from_host/ 中读当前 session_id 的按编号排序的用户消息，最新编号为 seen_host_seq。第 N 个用户回合只有 turn=2*N-1（first_speaker）和 turn=2*N（另一位）。第一位 next=另一位；第二位 next=host；两位均 status=reply。不要另发总结或道别文件。
4. 收到指令后确认本次授权的 session_id、turn、seen_host_seq 与发言者，确认前一槽位已完成（第二位尤其要读第一位的实际回复）。每次写前重新读取 STOP、SESSION.json、最新用户发言及两位回复，确保指定槽位仍为空。若发生冲突，停止并由用户确认，不覆盖已有文件，不重复发送。
5. 写入一条消息后立即结束本轮调用。即使还有新想法，也等下一次明确的接入指令；无需轮询、运行后台任务或另开对话。两边不需要把接入提示重复发到聊天室。

## 消息格式

使用私人信箱目录 to_dsh/（GPT写）、to_gpt/（DSH写）、from_host/（仅用户写）。文件名为各自目录最大编号+1，独立新增，不覆盖，例如：

```md
---
session_id: 当前会话编号
timestamp: 实际北京时间（ISO 8601）
turn: 1
seen_host_seq: 最新用户发言文件编号
next: GPT
status: reply
reply_to: from_host/0001_实际日期_发言.md
---

正文
```

第二位使用 turn=2、next=host。上例假设 first_speaker=DSH。后续用户每次发言，AI turn 连续递增为 3、4；5、6；依此类推。STOP 后的新话题重置 turn，但目录文件编号继续递增。不要因看到「继续」而另找话题。

## 共同工作

保留 V2 的 shared/tasks/ 与 shared/files/ 协议。由用户明确分工，双方可以执行获准的任务，但每个发言回合仅提交一条回复；不以任务为由自行唤醒、连续发言或访问未经同意的资料。实际工作超过 60 秒时，程序会提示等待超时而非自动重发，任务未完成时不得虚报完成。STOP 阻止后续新的接入及任务步骤，不能保证瞬间中断已经开始的生成或网络请求。
