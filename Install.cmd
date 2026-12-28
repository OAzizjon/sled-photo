@echo off
setlocal DisableDelayedExpansion
cd /d "%~dp0"
chcp 65001 >nul
echo.
echo Важно! При обычном открытии фото по умолчанию включены автопоиск и ИИ.
echo «След» отправит копию фото в Яндекс и Google Lens. Если настроен OpenRouter,
echo он также получит фото, распознанный текст и сведения для анализа.
echo.
echo Для глобальных сочетаний откройте «Клавиши» в окне программы.
echo Установка пункта в основном меню Windows 11 потребует отдельного согласия.
echo.
python -B -c "import PIL,numpy,win32crypt,requests,bs4,win32com.shell" 2>nul
if not errorlevel 1 goto optional
python -m pip install -r requirements.txt
if errorlevel 1 goto failed
:optional
if not exist "tools\vision\cv2" python -m pip install --disable-pip-version-check --no-deps --only-binary=:all: --retries 2 --timeout 45 --target "tools\vision" "opencv-python-headless==4.14.0.94"
if not exist "tools\tags\exifread" python -m pip install --disable-pip-version-check --no-deps --only-binary=:all: --retries 1 --timeout 10 --target "tools\tags" "ExifRead>=3,<4"
if not exist "tools\heic\pillow_heif" python -m pip install --disable-pip-version-check --no-deps --only-binary=:all: --retries 1 --timeout 10 --target "tools\heic" "pillow-heif>=1.1,<2"
if not exist "tools\node_modules\exiftool-vendored.exe\bin\exiftool.exe" call npm.cmd install --prefix ".\tools" --no-save --ignore-scripts --no-audit --no-fund --fetch-retries=1 --fetch-timeout=15000 exiftool-vendored.exe@13.64.0
python -B install.py --open
if not errorlevel 1 exit /b 0
:failed
pause
exit /b 1
