@echo off
setlocal
pushd "%~dp0" || exit /b 1
"%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe" -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\setup.ps1" %*
set "result=%ERRORLEVEL%"
popd
if not "%result%"=="0" if "%~1"=="" pause
exit /b %result%
