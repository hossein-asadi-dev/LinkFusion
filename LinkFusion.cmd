@echo off
setlocal
if not exist "%~dp0.venv\Scripts\pythonw.exe" (
  echo Run Setup.cmd before launching LinkFusion.
  pause
  exit /b 1
)
if "%~1"=="" (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0client\LinkFusion.pyw"
) else (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0client\LinkFusion.pyw" --profile "%~1"
)
