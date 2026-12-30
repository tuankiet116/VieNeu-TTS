@echo off
setlocal
chcp 65001 >nul
title TuanKiet x VieNeu
cd /d "%~dp0"

rem Mọi thứ app tải về nằm trong một thư mục này. Xoá thư mục là gỡ sạch app.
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
rem Cửa sổ có thanh tiến trình. Máy không mở được PowerShell thì cài ngay trong cửa sổ này.
if not exist "%DIR%" mkdir "%DIR%"
del "%DIR%\window-open" 2>nul
echo.
echo   Đang mở cửa sổ app...
start "TuanKiet x VieNeu" /min powershell.exe -NoProfile -ExecutionPolicy Bypass -WindowStyle Hidden -File "%CD%\apps\windows\window.ps1"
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

rem File này đứng một mình: tải mã nguồn mới nhất từ GitHub vào %DIR%\code rồi chạy bản ở đó.
rem Không tải được, hoặc app đang mở, thì dùng bản đã tải lần trước.
:download
if not defined VIENEU_SOURCE set "VIENEU_SOURCE=https://github.com/tuankiet116/VieNeu-TTS/archive/refs/heads/main.zip"
set "CODE=%DIR%\code"
echo.
echo   Đang lấy bản mới nhất của app...
if not exist "%DIR%" mkdir "%DIR%"
if exist "%CODE%-moi" rmdir /s /q "%CODE%-moi"
mkdir "%CODE%-moi"
curl.exe -fsSL --retry 3 --connect-timeout 10 -o "%DIR%\code.zip" "%VIENEU_SOURCE%"
if errorlevel 1 goto use_old
rem Bỏ qua các file mẫu có tên tiếng Việt, Windows không giải nén được và app không dùng.
tar.exe -xf "%DIR%\code.zip" -C "%CODE%-moi" --strip-components 1 --exclude "*/samples/*" 2>nul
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
if not exist "%CODE%\apps\studio.py" goto failed
:use_code
del "%DIR%\code.zip" 2>nul
rmdir /s /q "%CODE%-moi" 2>nul
rmdir /s /q "%CODE%-cu" 2>nul
"%CODE%\TuanKiet x VieNeu.bat"

:install
echo.
echo   Đang chuẩn bị app. Chỉ cần làm một lần, máy phải có mạng.
echo   Hãy giữ cửa sổ này mở.
echo.
if not exist "%DIR%" mkdir "%DIR%"
if exist "%DIR%\uv.exe" goto have_uv
echo   [1/3] Tải công cụ cài đặt...
curl.exe -fsSL --retry 3 -o "%DIR%\uv.zip" "https://github.com/astral-sh/uv/releases/download/0.14.0/uv-x86_64-pc-windows-msvc.zip"
if errorlevel 1 goto failed
tar.exe -xf "%DIR%\uv.zip" -C "%DIR%"
if errorlevel 1 goto failed
del "%DIR%\uv.zip"
:have_uv
echo   [2/3] Tải Python...
"%DIR%\uv.exe" venv --quiet --clear --no-config --managed-python --python 3.12 "%DIR%\env"
if errorlevel 1 goto failed
echo   [3/3] Tải thư viện, khoảng 65 MB...
"%DIR%\uv.exe" pip install --quiet --no-config --link-mode copy --python "%PY%" --only-binary :all: -r "apps\studio-requirements.txt"
if errorlevel 1 goto failed
copy /y "apps\studio-requirements.txt" "%DIR%\installed.txt" >nul
rmdir /s /q "%UV_CACHE_DIR%" 2>nul

:shortcut
if defined VIENEU_NO_SHORTCUT goto start
set "TARGET=%~f0"
set "ICON=%CD%\apps\studio_web\icon.ico"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([IO.Path]::Combine([Environment]::GetFolderPath('Desktop'),'TuanKiet x VieNeu.lnk'));$s.TargetPath=$env:TARGET;$s.WindowStyle=7;$s.IconLocation=$env:ICON;$s.WorkingDirectory=(Get-Location).Path;$s.Save()" >nul 2>&1

:start
"%PY%" -m apps.studio
if errorlevel 1 goto crashed
exit /b 0

:failed
echo.
echo   Chưa cài xong. Hãy kiểm tra mạng rồi mở lại file này, app sẽ cài tiếp.
goto hold
:crashed
echo.
echo   App đã dừng vì có lỗi. Hãy chụp màn hình cửa sổ này và gửi cho người hướng dẫn.
:hold
if defined VIENEU_WORKER exit /b 1
echo.
pause
exit /b 1
