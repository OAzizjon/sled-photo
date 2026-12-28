@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
start "" pythonw.exe -B "%~dp0Start.pyw" --capture
