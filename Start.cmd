@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if "%~1"=="" (
    start "" pythonw.exe -B "%~dp0Start.pyw"
) else (
    start "" pythonw.exe -B "%~dp0Start.pyw" "%~f1"
)
