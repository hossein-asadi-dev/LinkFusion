@echo off
setlocal
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo Run Setup.cmd before launching LinkFusion.
  pause
  exit /b 1
)
start "" "%~dp0.venv\Scripts\pythonw.exe" -I -B "%~dp0admin\panel.py"
