@echo off
set PYTHONPATH=%~dp0app;%~dp0site
set PYTHONDONTWRITEBYTECODE=1
set PYTHONIOENCODING=utf-8
cd /d %~dp0app
"%~dp0python\python.exe" run.py > COM1 2>&1
echo %ERRORLEVEL% > COM2
shutdown /s /t 0
