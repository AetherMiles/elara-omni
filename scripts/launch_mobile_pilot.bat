@echo off
setlocal
cd /d "%~dp0.."

if exist "D:\projects\developer-hub\.venv_desktop\Scripts\python.exe" (
  "D:\projects\developer-hub\.venv_desktop\Scripts\python.exe" "scripts\mobile_pilot_console.py" %*
) else (
  python "scripts\mobile_pilot_console.py" %*
)
endlocal
