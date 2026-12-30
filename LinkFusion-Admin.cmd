@echo off
setlocal
start "" "%~dp0.venv\Scripts\pythonw.exe" -I -B "%~dp0admin\panel.py"
