@echo off
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0fake-agent.ps1" %*
exit /b %ERRORLEVEL%
