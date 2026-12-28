@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
if /i "%~1"=="--install-current-user" goto current
start "" pythonw.exe -B "%~dp0Menu.pyw"
exit /b %errorlevel%
:current
python.exe -B "%~dp0menu_setup.py" --install-current-user
exit /b %errorlevel%
