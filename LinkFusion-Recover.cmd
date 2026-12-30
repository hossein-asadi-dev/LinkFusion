@echo off
setlocal
"%~dp0.venv\Scripts\python.exe" -B "%~dp0client\windows_routing.py" --unlock
if errorlevel 1 pause
