@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  set "PY=python"
) else (
  set "PY=py -3"
)
if not defined CHATROOM_MAILBOX_REPO (
  set /p "CHATROOM_MAILBOX_REPO=Your PRIVATE mailbox (owner/repository): "
)
%PY% app.py
pause
