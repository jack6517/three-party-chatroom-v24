@echo off
cd /d "%~dp0"
where py >nul 2>nul
if errorlevel 1 (
  set "PY=python"
) else (
  set "PY=py -3"
)
powershell.exe -NoProfile -NonInteractive -Command "$tokens=$null; $errs=$null; [void][System.Management.Automation.Language.Parser]::ParseFile((Join-Path (Get-Location) 'bridge.ps1'),[ref]$tokens,[ref]$errs); if ($errs.Count -gt 0) { $errs | ForEach-Object { $_.Message }; exit 1 }"
if errorlevel 1 (
  echo PowerShell syntax check failed. Build canceled.
  pause
  exit /b 1
)
%PY% -m unittest test_v22 test_browser_relay test_v23_edge test_settings_io test_bridge_command test_v24 test_public_config test_local_reply test_git_reply -q
if errorlevel 1 (
  echo Tests failed. Build canceled.
  pause
  exit /b 1
)
%PY% -c "import PyInstaller, webview" >nul 2>nul
if errorlevel 1 (
  echo Missing build dependencies: pyinstaller and pywebview.
  echo Please prepare the Windows build environment.
  pause
  exit /b 1
)
%PY% -m PyInstaller --noconfirm --clean --onefile --windowed --name ThreePartyChatroomV241 --add-data "index.html;." --add-data "bridge.ps1;." --collect-all webview --collect-all pythonnet --collect-all clr_loader app.py
if errorlevel 1 (
  echo Build failed. Please check the details.
  pause
  exit /b 1
)
echo Build complete: dist\ThreePartyChatroomV241.exe
pause
