@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
start "" pythonw.exe -B "%~dp0menu_setup.py" --remove-certificate
