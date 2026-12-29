# V2.4.1 test results · 2026-12-29

Baseline: exact public V2.4 commit `4808eb00328a147c943bb1f0ca238177e81de341`; all 32 baseline source blobs were verified against Git object SHA before editing.

## Passed locally (no real account data)

- `python -m unittest discover -q` — **96 tests, 0 failures, 0 errors, 0 skips** (79 existing public V2.4 tests + 17 new tests).
- `node test_ui_state.js` — owner round controls, draft retention, per-slot fallback, explicit local-return UI POST, STOP.
- `node "Edge扩展/test_bridge.cjs"` — original delivery simulation, draft/idle checks, unique send button, uncertain delivery safeguards.
- `node "Edge扩展/test_reply.cjs"` — matching latest user and assistant containers only, generation/ambiguity/wrong-marker/wrong-prompt/changed-tab/newer-message rejection.
- Actual localhost offline preview: started HTTP server and opened authenticated preview UI and state endpoint (no live credentials).
- Local Git object store test: real temporary Git commit and branch update; simulated external STOP between last head check and ref update rejected non-fast-forward reply; earlier reply and STOP preserved.
- Extension permission review: activeTab, scripting, localhost host permission only; no broad history, cookies, or credential permission.
- Targeted public-source scan: no private mailbox owner/name, personal conversation identifier, private notes, hardcoded PAT or private key found. This is a targeted scan, not an exhaustive formal security audit.

## What is not verified

This environment did not build a Windows EXE or run a real Windows UIA/Edge/GPT/DSH/private-GitHub session. Browser DOM tests are simulations, not live website acceptance. REST/GitHub calls in tests are simulated, with a real local Git object store test specifically checking the commit/STOP race. Follow the real-machine A–I acceptance steps in REPRODUCE.md before claiming end-to-end live verification. Manual copy-and-paste mode requires the user to submit actual model output.
