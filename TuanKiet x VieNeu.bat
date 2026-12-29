@echo off
setlocal
chcp 65001 >nul
title TuanKiet x VieNeu
cd /d "%~dp0"
if not exist "apps\studio.py" goto not_extracted

rem Mọi thứ app tải về nằm trong một thư mục này. Xoá thư mục là gỡ sạch app.
if not defined VIENEU_APPDIR set "VIENEU_APPDIR=%LOCALAPPDATA%\TuanKietVieNeu"
set "DIR=%VIENEU_APPDIR%"
set "UV_CACHE_DIR=%DIR%\tam"
set "UV_PYTHON_INSTALL_DIR=%DIR%\python"
set "HF_HOME=%DIR%\model"
set "HF_HUB_DISABLE_SYMLINKS_WARNING=1"
set "VIENEU_HOME=%DIR%\data"
set "PYTHONPATH=%CD%\src"
set "PYTHONUTF8=1"
set "PY=%DIR%\env\Scripts\python.exe"

if not exist "%PY%" goto install
fc /b "apps\studio-requirements.txt" "%DIR%\installed.txt" >nul 2>&1
if errorlevel 1 goto install
goto start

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
if defined VIENEU_NO_SHORTCUT goto start
set "TARGET=%~f0"
set "ICON=%CD%\apps\studio_web\icon.ico"
powershell -NoProfile -Command "$s=(New-Object -ComObject WScript.Shell).CreateShortcut([IO.Path]::Combine([Environment]::GetFolderPath('Desktop'),'TuanKiet x VieNeu.lnk'));$s.TargetPath=$env:TARGET;$s.IconLocation=$env:ICON;$s.WorkingDirectory=(Get-Location).Path;$s.Save()" >nul 2>&1

:start
"%PY%" -m apps.studio
if errorlevel 1 goto crashed
exit /b 0

:not_extracted
echo.
echo   Hãy giải nén file zip trước: bấm chuột phải vào file zip, chọn "Extract All".
echo   Sau đó mở file này trong thư mục vừa giải nén.
goto hold
:failed
echo.
echo   Chưa cài xong. Hãy kiểm tra mạng rồi mở lại file này, app sẽ cài tiếp.
goto hold
:crashed
echo.
echo   App đã dừng vì có lỗi. Hãy chụp màn hình cửa sổ này và gửi cho người hướng dẫn.
:hold
echo.
pause
exit /b 1
