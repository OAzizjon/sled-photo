@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
start "" pythonw.exe -B "%~dp0hotkey_setup.py"
