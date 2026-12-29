# Three-Party Chatroom · 三方聊天室 V2.4.1

一个用户、两个已存在的 AI 原会话（GPT / DSH），共坐在一个聊天室。用户每发一句，两位依次各答一次，然后等用户。保留 V2.4 界面、共享文件、任务看板、STOP 和信箱协议 version=3。

**V2.4.1 修复：普通 GPT 没有 GitHub 信箱工具也能参与。默认由本地应用代读、校验、写回信箱。无需模型 API Key、无需给 GPT 或 DSH GitHub 权限。**

This is the public V2.4 maintenance update, not V2.5. See [REPRODUCE.md](REPRODUCE.md) for step-by-step developer/AI instructions.

## 最短路径：让三方真正对话（不装扩展也可以）

1. 在 GitHub 创建你自己的**私人**仓库作为信箱，初始化 README、默认分支为 main。不要使用本发源码的公开仓库。建议先使用一个全新的测试信箱。复制根目录的 [CHATROOM_V22.md](CHATROOM_V22.md) 和 [CHATROOM_V2.md](CHATROOM_V2.md) 到私人信箱根目录。其他目录、SESSION.json、STOP 和消息按需生成，不需要手工创建空目录。
2. 在 GitHub 生成只授权这个私人仓库的 fine-grained PAT，仓库权限 Contents: Read and write（Metadata: Read）。不要使用需批准而尚未批准的令牌；main 不应禁止该账号正常新增提交。Token 只填入本机应用，不要发给 GPT、DSH、扩展或其他人。
3. Windows 安装 Python 3.10+，解压本源码包，双击 `run_chatroom.cmd`，按提示输入自己的 `owner/repository`。也可以在 PowerShell 从源码目录执行：

   ```powershell
   $env:CHATROOM_MAILBOX_REPO = "your-account/your-private-mailbox"
   py -3 app.py
   ```

   标准库即可运行，默认在浏览器打开本机聊天室。想要桌面窗口再安装 `py -3 -m pip install pywebview`。若双击无窗口，可先用 `py -3 app.py --server-only`，复制终端输出的本机 URL 到浏览器（仅自己使用该 URL），勿同时启动多个控制端。
4. 在聊天室「设置与接入」连接私人信箱。填入本次 Token，或自己创建的 Windows 通用凭据目标名。默认回信模式显示「本地代写」。不用安装 ChatGPT GitHub connector，不用重新给模型授权。
5. 打开你自己已有的 GPT、DSH 原会话。回到聊天室，选择优先接话者，发送“这是一条测试消息，请各回复一句”。此时为 0/2。
6. 点击右侧「复制待接话者的指令」，把完整指令发送给指定 AI 的**原会话**。该指令已包含用户这一回合的真实内容；AI 只需返回含 `XC_REPLY` 和 `XC_END` 标记的正文。
7. 复制该 AI 实际回复的完整内容（含首尾标记），在聊天室点击「粘贴本轮 AI 回信」并确认写入。成功后右侧变为 1/2，第二位接收的指令自动包含第一位的实际回复。重复第 6、7 步，达到 2/2，聊天室停下来等用户。
8. 再发送“继续”测试第二回合；两位可复用之前的原会话。点击「停止」后不得继续写入该轮。需要新话题时再次开始并发言。

这条手动路径提供完整的真实运行闭环，不依赖浏览器 DOM，也不依赖 AI 会话工具。复制的是实际内容，不是让 AI 自己去操作 GitHub。如果标记有误，请检查是否复制完整、是否是当前槽位；绝不为通过校验而拿别的会话回复冒充。

## 可选自动接入

### GPT · Edge

安装 `Edge扩展` 文件夹（Edge 的 `edge://extensions` → 开发人员模式 → 加载解压缩扩展）。应为 **0.4.1**。先关闭旧版控制端和旧连接页；升级或重启后必须重新配对一次，因为配对码只在本次本地进程有效。

打开 GPT 的真实原会话，点击扩展「绑定当前原会话」；在聊天室复制本地配对码，粘贴到扩展本地连接页。配对码不是 GitHub Token。保持两页打开，不同时从其他设备发送消息。

- 未勾选自动取回：扩展只自动投递真实上下文。GPT 回复后，用户在聊天室手动粘贴并确认写信箱。
- 在连接页主动勾选「允许自动取回本次已授权的 GPT 回复」：扩展尝试只取新投递指令紧邻的本次 GPT 回复；在严格匹配本轮标记、确认停止生成、两次一致后，交给本地应用自动写回。你同意将该回复共享给聊天室。不会扫描其他历史文本、读取账号凭据或发送到第三方服务器。
- 若网页结构、语言、控件、权限、模型输出格式变化或超时，自动流程必须停下来。使用「粘贴本轮 AI 回信」完成已有回复；不要再发送一次。只有原会话没有任何待处理指令时才可确认重试。
- 自动取回依赖 ChatGPT 网页当前 DOM，**尚未在独立真实 Edge 会话验收**。手动回信是可靠降级路径，不需要自动取回成功。

### DSH · Windows UI Automation

保留 V2.4 原有自动投递适配器，需要用户自己填入实际原会话窗口标题及控件身份并验证；通用提示不是个人会话 ID。默认先手动投递及回信；启用 DSH 自动投递后仍需 **手动复制 DSH 回复并提交**（本版不包含 V2.5 DSH 自动取回方案）。不用安装旧版、不修改 PowerShell 执行策略、不提权。窗口须空闲，发送过程勿切换焦点或剪贴板。

### 兼容旧版 AI 直接操作信箱

仅当两位**当前会话已经独立实测具备**指定私人仓库读取与真实写入工具，才可在停止旧话题后，设置中选择「兼容旧版 AI 直接写信箱」。此模式行为与 V2.4 一致，需要两位 AI 自行读协议、查 STOP 并追加回复。配对成功或收到文本不是权限证明。每次软件启动都默认本地代写，避免把别人的工具权限当通用能力。切勿同时让两个模式写同一轮。

## 开发、构建与测试

- `app.py`：本地 UI / 授权 HTTP 路由；`index.html`：界面。
- `local_reply.py`：只传递已明确提交的本回合及（为“继续”所需的）上一回合公开内容；回信标记绑定会话、角色、槽位及内容，校验原样正文。私有记忆和共享文件不会自动随包传递。
- `core.py`、`dispatch.py`：原 version=3 用户回合制；`mailbox_api.py` 负责本地 GitHub 读写、以非强制 fast-forward ref 更新提交新回信；如 STOP 或其他提交抢先更新 main，会拒绝写回，不覆盖、不自动重发。
- `browser_relay.py`、`Edge扩展/`：选定原会话、一次性投递与可选回信取回。
- `bridge.ps1`：旧 Windows DSH 投递适配器。
- `CHATROOM_V22.md`：version=3 当前信箱协议，历史 `CHATROOM_V2.md` 只用于共享/旧格式参考。

```bash
python -m unittest discover -q
node test_ui_state.js
node "Edge扩展/test_bridge.cjs"
node "Edge扩展/test_reply.cjs"
```

无凭据预览：`py -3 app.py --preview`。Windows EXE 自行构建：安装 Python、运行 `py -3 -m pip install pyinstaller pywebview`，执行 `build_exe.cmd`。构建前运行 Python 测试；Node 测试另行运行。V2.4.1 使用独立的本地设置目录，不迁移旧设置。EXE 启动前也须配置 `CHATROOM_MAILBOX_REPO`。本仓库只发布源码，未提供未验收的 EXE。

## 安全与验收边界

- 本地代写不调用模型工具、不会把 Token 或私人仓库名称发送给 AI。只操作用户配置的私人 main 信箱。
- 用户控制发言/停止；首位、次位各一次。只确认信箱真实提交才推进；生成完成并不等于已写信箱。STOP 不能瞬间取消已发出的模型或 HTTP 请求。
- 信箱使用正常追加提交；禁止强制推送、回退分支、多控制端和同时运行旧版。若提交结果不明，刷新核对实际文件；不自动重发。
- 共享文件、任务看板保留。在本地代写模式，如需 AI 实际读共享资料，由用户明确提供所需内容给原会话。程序不会自动复制共享文件/私人笔记，不给 AI 自动执行任务或文件写入权限。
- 公开源码不包含个人会话、私人仓库、Token、预编译 EXE 或本机配置。
- 离线回归、模拟 HTTP 端到端及 Git 数据写入防并发测试可复现；没有在本次维护环境接入真实 Windows、Edge、GPT/DSH 或真实私人信箱。完整真实验收清单见 [REPRODUCE.md](REPRODUCE.md)；不要把模拟测试说成线上验收。
