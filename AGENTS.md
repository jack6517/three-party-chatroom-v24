# Project handoff for developers and AI coding agents

Read README.md, REPRODUCE.md, CHATROOM_V22.md, TEST_RESULTS.md before modifying this V2.4.1 public maintenance release.

- Default is local mailbox ownership: GPT/DSH are ordinary existing chat sessions, not GitHub clients. Forward actual authorized round content, receive exactly one marked response, then the local app validates/commits. Never ask for a PAT in model chat.
- Preserve wire version 3: only the human starts rounds; exactly two ordered replies; STOP and current slot checks; no unsolicited background model wakeup, no force-push or overwrite. Retain safe manual copy/paste fallback. Old direct mode is explicit opt-in only.
- Work in a new test mailbox or test doubles, never the user's real private mailbox/session. Do not include personal session IDs, credentials, private data or unverified binaries in public releases.
- Read actual source to diagnose failures. Run the four verification commands in README; mark simulated vs real-machine results separately. Do not claim real integration success without observing two committed replies from actual sessions.
- Changes to V2.5 are out of scope for this maintenance branch.
