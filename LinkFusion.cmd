@echo off
setlocal
if "%~1"=="" (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0client\LinkFusion.pyw"
) else (
  start "" "%~dp0.venv\Scripts\pythonw.exe" "%~dp0client\LinkFusion.pyw" --profile "%~1"
)
