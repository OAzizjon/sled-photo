@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
python -B install.py --remove
if not errorlevel 1 exit /b 0
pause
exit /b 1
