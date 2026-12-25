@echo off
cd /d "%~dp0"
set PY=%~dp0..\developer-hub\.venv_desktop\Scripts\python.exe
if not exist "%PY%" set PY=D:\projects\developer-hub\.venv_desktop\Scripts\python.exe
if not exist "%PY%" set PY=python
"%PY%" -m elara_omni.server --host 0.0.0.0 --port 8765 %*
