@echo off
setlocal enabledelayedexpansion
REM ============================================================
REM   JIUMIN-Video Analysis Tool - Start Web UI
REM   ASCII-only for maximum CMD compatibility.
REM ============================================================
cd /d "%~dp0"

set "HAS_ERROR=0"

REM --- Self-check 1: venv ---
echo [Self-check] virtual environment ...
if not exist ".venv\Scripts\python.exe" goto LBL_NO_VENV
echo   OK
call .venv\Scripts\activate.bat >NUL 2>NUL
goto LBL_VENV_OK

:LBL_NO_VENV
echo   [ERROR] .venv not found. Please run install-win.bat first.
pause
exit /b 1

:LBL_VENV_OK

REM --- Self-check 2: dependencies ---
echo [Self-check] Python dependencies ...
python -c "import fastapi, uvicorn, cv2, scenedetect, librosa" 2>NUL
if errorlevel 1 goto LBL_REINSTALL_DEPS
echo   OK
goto LBL_DEPS_OK

:LBL_REINSTALL_DEPS
echo   [WARN] Missing dependencies. Reinstalling ...
python -m pip install -r requirements.txt

:LBL_DEPS_OK

REM --- Self-check 3: ffmpeg ---
echo [Self-check] ffmpeg ...
if exist "ffmpeg_bin\ffmpeg.exe" goto LBL_FFMPEG_OK
where ffmpeg >NUL 2>NUL
if not errorlevel 1 goto LBL_FFMPEG_SYS
echo   not found. Downloading from BtbN ...
python scripts\install_ffmpeg.py
if not exist "ffmpeg_bin\ffmpeg.exe" goto LBL_NO_FFMPEG
echo   OK (downloaded to ffmpeg_bin\)
goto LBL_FFMPEG_OK

:LBL_FFMPEG_SYS
echo   OK (system PATH)
goto LBL_FFMPEG_OK

:LBL_NO_FFMPEG
echo   [ERROR] ffmpeg download failed. Please run install-win.bat or place
echo   ffmpeg.exe manually in ffmpeg_bin\

:LBL_FFMPEG_OK

REM --- Self-check 4: API Key ---
echo [Self-check] API Key configuration ...
set "API_OK=0"
if exist "data\settings.json" goto LBL_CHECK_KEY
goto LBL_NO_KEY

:LBL_CHECK_KEY
findstr /C:"dashscope_api_key" data\settings.json >NUL 2>NUL
if errorlevel 1 goto LBL_NO_KEY
for /f "tokens=2 delims=:," %%k in ('findstr /C:"\"dashscope_api_key\"" data\settings.json') do (
    set "KEY=%%~k"
    set "KEY=!KEY: =!"
    set "KEY=!KEY:"=!"
    if not "!KEY!"=="" if not "!KEY!"=="null" set "API_OK=1"
)
if "!API_OK!"=="1" goto LBL_KEY_OK

:LBL_NO_KEY
echo   [INFO] API Key not configured - will be set in the Web UI.
echo          After browser opens, click [Settings] in the top-right
echo          corner and paste your DashScope API Key.

:LBL_KEY_OK
echo   OK

:LBL_KEY_DONE

REM --- Read port ---
set "PORT=8765"
if exist "data\settings.json" (
    for /f "tokens=2 delims=:," %%p in ('findstr /C:"\"web_port\"" data\settings.json') do (
        set "PORT=%%~p"
        set "PORT=!PORT: =!"
        set "PORT=!PORT:"=!"
    )
)

echo.
echo ============================================================
echo   JIUMIN-Video Analysis Tool - Web UI
echo ============================================================
echo   URL:    http://127.0.0.1:!PORT!
echo   Logs:   logs\app.log
echo   Stop:   Ctrl+C
echo ============================================================
if "!API_OK!"=="0" echo   Tip: Click [Settings] in the top-right to configure API Key.
echo.

REM --- Auto-open browser after 2 seconds ---
start "" /b cmd /c "timeout /t 2 /nobreak >nul && start http://127.0.0.1:!PORT!"

REM --- Start server (persistent) ---
python serve.py

echo.
echo [INFO] Server stopped
pause