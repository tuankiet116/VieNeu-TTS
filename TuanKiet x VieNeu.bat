@echo off
rem Keep this file plain ASCII with CRLF line ends: cmd.exe loses its place in anything else.
rem What people read is in apps\windows\*.txt (UTF-8).
setlocal
chcp 65001 >nul
rem Started from a PowerShell 7 window, Windows PowerShell would load the modules of version 7 and fail.
set "PSModulePath="
set "PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%PS%" set "PS=pwsh.exe"
title TuanKiet x VieNeu
cd /d "%~dp0"

rem Everything the app downloads goes into this one folder. Deleting it removes the app.
if not defined VIENEU_APPDIR set "VIENEU_APPDIR=%LOCALAPPDATA%\TuanKietVieNeu"
set "DIR=%VIENEU_APPDIR%"
if not exist "apps\studio.py" goto download
set "UV_CACHE_DIR=%DIR%\tam"
set "UV_PYTHON_INSTALL_DIR=%DIR%\python"
set "HF_HOME=%DIR%\model"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "VIENEU_HOME=%DIR%\data"
set "PYTHONPATH=%CD%\src"
set "PYTHONUTF8=1"
set "PY=%DIR%\env\Scripts\python.exe"

if defined VIENEU_WORKER goto work
rem The window with the progress bar. Where PowerShell cannot open it, install in this console.
if not exist "%DIR%" mkdir "%DIR%"
del "%DIR%\window-open" 2>nul
type "apps\windows\mo-cua-so.txt"
start "TuanKiet x VieNeu" /min "%PS%" -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%CD%\apps\windows\window.ps1"
for /l %%i in (1,1,20) do (
    if exist "%DIR%\window-open" exit /b 0
    ping -n 2 127.0.0.1 >nul
)

:work
if not exist "%PY%" goto install
fc /b "apps\studio-requirements.txt" "%DIR%\installed.txt" >nul 2>&1
if errorlevel 1 goto install
if defined VIENEU_NEW_CODE goto shortcut
goto start

rem This file is alone: download the latest code from GitHub into %DIR%\code and run the copy there.
rem Offline, or while the app is open, use the code downloaded last time.
rem curl and tar get relative names, because they cannot open a path like C:\Users\Nguyen with accents.
:download
if not defined VIENEU_SOURCE set "VIENEU_SOURCE=https://github.com/tuankiet116/VieNeu-TTS/archive/refs/heads/main.zip"
set "CODE=%DIR%\code"
echo.
echo   TuanKiet x VieNeu
echo   Downloading...
if not exist "%DIR%" mkdir "%DIR%"
cd /d "%DIR%"
if errorlevel 1 goto no_code
if exist "%CODE%-moi" rmdir /s /q "%CODE%-moi"
mkdir "%CODE%-moi"
curl.exe -fsSL --retry 3 --connect-timeout 10 -o code.zip "%VIENEU_SOURCE%"
if errorlevel 1 goto use_old
rem Without the samples: Windows cannot unpack their names, and the app does not use them.
tar.exe -xf code.zip -C code-moi --strip-components 1 --exclude "*/samples/*" 2>nul
if not exist "%CODE%-moi\apps\studio.py" goto use_old
if not exist "%CODE%-moi\src\vieneu_utils" goto use_old
if exist "%CODE%-cu" rmdir /s /q "%CODE%-cu"
if not exist "%CODE%" goto put_new
move "%CODE%" "%CODE%-cu" >nul 2>&1
if errorlevel 1 goto use_old
:put_new
move "%CODE%-moi" "%CODE%" >nul 2>&1
if errorlevel 1 goto put_back
set "VIENEU_NEW_CODE=1"
goto use_code
:put_back
if exist "%CODE%-cu" move "%CODE%-cu" "%CODE%" >nul 2>&1
:use_old
if not exist "%CODE%\apps\studio.py" goto no_code
:use_code
del "%DIR%\code.zip" 2>nul
rmdir /s /q "%CODE%-moi" 2>nul
rmdir /s /q "%CODE%-cu" 2>nul
"%CODE%\TuanKiet x VieNeu.bat"

:install
type "apps\windows\dang-cai.txt"
if not exist "%DIR%" mkdir "%DIR%"
if exist "%DIR%\uv.exe" goto have_uv
echo   [1/3] uv
pushd "%DIR%"
curl.exe -fsSL --retry 3 -o uv.zip "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip"
if not errorlevel 1 tar.exe -xf uv.zip
del uv.zip 2>nul
popd
if not exist "%DIR%\uv.exe" goto failed
:have_uv
echo   [2/3] Python
"%DIR%\uv.exe" venv --quiet --clear --no-config --managed-python --python 3.12 "%DIR%\env"
if errorlevel 1 goto failed
echo   [3/3] Python packages, 65 MB
"%DIR%\uv.exe" pip install --quiet --no-config --link-mode copy --python "%PY%" --only-binary :all: -r "apps\studio-requirements.txt"
if errorlevel 1 goto failed
copy /y "apps\studio-requirements.txt" "%DIR%\installed.txt" >nul
rmdir /s /q "%UV_CACHE_DIR%" 2>nul

:shortcut
if defined VIENEU_NO_SHORTCUT goto start
set "TARGET=%~f0"
set "ICON=%CD%\apps\studio_web\icon.ico"
"%PS%" -NoProfile -ExecutionPolicy Bypass -File "%CD%\apps\windows\shortcut.ps1" >nul 2>&1

:start
"%PY%" -m apps.studio
if errorlevel 1 goto crashed
exit /b 0

:no_code
rem Nothing is downloaded yet, so the message is written here, as character codes.
echo.
echo   Cannot download the app. Check the internet connection, then open this file again.
if defined VIENEU_WORKER exit /b 1
if defined VIENEU_NO_BROWSER exit /b 1
"%PS%" -NoProfile -Command "[void](New-Object -ComObject WScript.Shell).Popup([Net.WebUtility]::HtmlDecode('Ch&#432;a t&#7843;i &#273;&#432;&#7907;c app. H&#227;y ki&#7875;m tra m&#7841;ng r&#7891;i m&#7903; l&#7841;i file n&#224;y.'),0,'TuanKiet x VieNeu',48)"
exit /b 1

:failed
type "apps\windows\chua-cai-xong.txt"
goto hold
:crashed
type "apps\windows\app-dung.txt"
:hold
if defined VIENEU_WORKER exit /b 1
echo.
pause
exit /b 1
