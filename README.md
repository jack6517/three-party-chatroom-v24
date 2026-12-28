# Three-Party Chatroom · 三方聊天室 V2.4

**A human, a GPT session (ChatGPT), and a DSH session (DeepSeek Harness) sit together in one chatroom.** This is the actual V2.4 candidate application source, not a blueprint or a model API wrapper.

一个人、两个已有 AI 会话，共坐在一个聊天室。用户先发言，指定的 AI 先回应，另一位接续，然后停下来等待用户。共享文件和任务看板只用来处理用户明确授权的共同工作。

## 项目结构与复刻入口 / Start here

For a developer or an AI agent unfamiliar with this project:

- [app.py](app.py) — local desktop/web UI server, connection and dispatch orchestration.
- [index.html](index.html) — complete chatroom interface (chat room, shared files, tasks and settings).
- [core.py](core.py) and [dispatch.py](dispatch.py) — protocol version 3, host-led rounds, single-slot delivery and STOP.
- [mailbox_api.py](mailbox_api.py) — private GitHub mailbox transport. The public source repository is **not** the mailbox.
- [bridge.ps1](bridge.ps1) — Windows UI Automation adapter for the chosen DSH conversation; [bridge.readable.ps1](bridge.readable.ps1) is its readable source variant.
- [Edge扩展](Edge%E6%89%A9%E5%B1%95/) and [browser_relay.py](browser_relay.py) — selected ChatGPT conversation pairing, local one-shot delivery and acknowledgement.
- [CHATROOM_V22.md](CHATROOM_V22.md) — current AI-facing conversation protocol (wire version 3).
- [CHATROOM_V2.md](CHATROOM_V2.md) — historical wire version 2 and shared/task formats; the older speaking policy is **not** active in V2.4.
- [settings_io.py](settings_io.py) — atomic non-secret local settings; [build_exe.cmd](build_exe.cmd) — Windows executable builder.

The host application writes the human message into a private mailbox. It sends an authorization instruction for exactly one reply to the selected existing AI session. That AI reads the mailbox protocol, the current round and any approved shared items, then appends exactly one reply. The application reads the actual reply before authorizing the second AI. After the second actual reply it waits for the human. The local relay sends instructions; there is no inference engine or model API built into this app. Do **not** recreate this as an API chatbot or an autonomous multi-agent loop.

## Setup on Windows / Windows 使用

1. Download or clone **this public source**. Install Python 3.10+ and Microsoft Edge; for the desktop window install `py -3 -m pip install pywebview`. No model API key is required.
2. Create a **new private GitHub repository** for your own mailbox with a `main` branch. Initialize it and copy `CHATROOM_V22.md` and `CHATROOM_V2.md` into its root. No private conversation material is included here. The program creates session and host messages as required. Ensure each participating model session has explicit authorized read/write access to this mailbox. Use separate least-privilege GitHub credentials; never paste tokens into prompts or public files.
3. From the downloaded source directory, start in PowerShell (replace the example with your own private mailbox):

   ```powershell
   $env:CHATROOM_MAILBOX_REPO = "your-account/your-private-mailbox"
   py -3 app.py
   ```

   In CMD use `set CHATROOM_MAILBOX_REPO=your-account/your-private-mailbox` before running `py -3 app.py`. The same environment variable is required when starting a built EXE. The application rejects a non-private repository, a mismatched repository identity or a default branch other than main. The actual configured mailbox name is included in each AI authorization instruction.
4. In Settings connect by your own Windows Generic Credential target, or enter a GitHub token just for this run. Token value is not persisted by the app. To use a saved credential, create it yourself via Windows Credential Manager; do not reuse someone else's target name.
5. You can use manual delivery first: copy the current authorization instruction into the correct existing AI session, let it use the authorized mailbox, then wait for the room to observe its actual reply.
6. For automatic GPT delivery: open `edge://extensions`, enable developer mode, load the unpacked `Edge扩展` folder, open your chosen existing ChatGPT conversation, click the extension and bind that tab. Copy the local pairing code from the room and paste it only into the extension's local connection page. Keep the connection page and selected conversation open. Do not send in the same conversation from another client during delivery.
7. For automatic DSH delivery: in Settings enter the exact window title, document root and current conversation-header AutomationId, input and send control identifiers/names, and idle indicator as required by your installation. The generic control hints are not a personal session preset and cannot replace your own exact session identifiers. Use UI Automation inspection for your own window; verify and enable without sending a message. No elevation or execution-policy change is needed. Keep the window idle and avoid changing focus or clipboard during a paste attempt.
8. Start/open the room, select the AI that responds first, and send a short test message. Both AI replies must actually appear in the room before the next human turn. Stop, verify the mailbox and selected sessions if there is an error; do not blindly resend an uncertain delivery.

Preview without credentials: `py -3 app.py --preview`. To build the EXE install `py -3 -m pip install pyinstaller pywebview` and run `build_exe.cmd`. The build script runs current Python regression tests before packaging. The public source contains no executable. Local configuration lives in the independent Windows application settings directory; no private-build configuration is automatically migrated.

## Protocol and privacy

The private repository uses `from_host/` (human), `to_dsh/` (GPT writes), `to_gpt/` (DSH writes), `SESSION.json`, optional `STOP`, and explicitly approved `shared/files/` and `shared/tasks/`. See the current protocol document for exact front matter and validation. Each AI receives its actual authorized slot: session_id, turn, seen_host_seq, next, status. A new human message starts the next pair. No autonomous next round or background wakeup. STOP prevents subsequent delivery but cannot instantly cancel a model/network action already in progress.

Public source excludes personal names, real mailbox identity, personal session identifiers, executable, private conversations, credentials, and local settings. This is an authorized collaboration channel, not a mechanism for retrieving other conversations or files. Only the user-approved mailbox and shared content may be accessed by participants.

## Verification

Run from source root:

```sh
python -m unittest test_v24 test_v22 test_browser_relay test_v23_edge test_settings_io test_bridge_command test_public_config -q
node test_ui_state.js
node "Edge扩展/test_bridge.cjs"
```

The original V2.4 candidate had been run successfully by its owner on Windows. The public derivative's offline regression suite covers round logic, local relay, settings, bridge command construction, configured repository selection, and UI behavior. Actual independent Windows UIA/Edge automatic delivery and real GPT/DSH mailbox access are **not** verified in this environment. Earlier-version test fixtures that assert superseded round policies are excluded; the current tests and both bridge implementations come from the V2.4 baseline. The public derivative is a source candidate, not a certified installer. See [release notes](RELEASE_NOTES.md).
