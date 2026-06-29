@echo off
REM ============================================================
REM   JIUMIN-Video Analysis Tool - Windows installer
REM   ASCII-only for maximum CMD compatibility.
REM   API key is configured inside the Web UI (Settings).
REM ============================================================
cd /d "%~dp0"

echo ============================================================
echo   JIUMIN-Video Analysis Tool - Installer
echo ============================================================
echo.

REM --- [1/5] Check Python ---
echo [1/5] Checking Python ...
where python >NUL 2>NUL
if errorlevel 1 goto LBL_NO_PYTHON
python --version
goto LBL_PY_OK

:LBL_NO_PYTHON
echo   [ERROR] Python 3.10+ not found.
echo   Please install from python.org and check "Add Python to PATH".
pause
exit /b 1

:LBL_PY_OK

REM --- [2/5] Check ffmpeg ---
echo.
echo [2/5] Checking ffmpeg ...
if exist "ffmpeg_bin\ffmpeg.exe" goto LBL_FFMPEG_OK
where ffmpeg >NUL 2>NUL
if not errorlevel 1 goto LBL_FFMPEG_SYS
echo   ffmpeg not found. Downloading from BtbN/ffmpeg-builds ...
python scripts\install_ffmpeg.py
if not exist "ffmpeg_bin\ffmpeg.exe" goto LBL_NO_FFMPEG
echo   ffmpeg installed: ffmpeg_bin\ffmpeg.exe
goto LBL_FFMPEG_OK

:LBL_FFMPEG_SYS
echo   ffmpeg (system PATH): OK
goto LBL_FFMPEG_OK

:LBL_NO_FFMPEG
echo   [ERROR] ffmpeg install failed.
echo   Please install ffmpeg manually: https://ffmpeg.org/download.html
echo   Or place ffmpeg.exe in ffmpeg_bin\
pause
exit /b 1
echo.

:LBL_FFMPEG_OK

REM --- [3/5] Create venv ---
echo.
echo [3/5] Creating virtual environment ...
if exist ".venv\Scripts\python.exe" goto LBL_VENV_OK
python -m venv .venv
if errorlevel 1 goto LBL_VENV_FAIL
echo   venv created
goto LBL_VENV_OK

:LBL_VENV_FAIL
echo   [ERROR] Failed to create virtual environment
pause
exit /b 1

:LBL_VENV_OK

REM --- [4/5] Install dependencies ---
echo.
echo [4/5] Installing dependencies (1-3 minutes on first run) ...
call .venv\Scripts\activate.bat
if errorlevel 1 goto LBL_VENV_ACTIVATE_FAIL

python -m pip install --upgrade pip --quiet
if errorlevel 1 goto LBL_PIP_UPGRADE_FAIL

python -m pip install -r requirements.txt
if errorlevel 1 goto LBL_PIP_INSTALL_FAIL
echo   Dependencies installed
goto LBL_PIP_OK

:LBL_VENV_ACTIVATE_FAIL
echo   [ERROR] Failed to activate venv
pause
exit /b 1

:LBL_PIP_UPGRADE_FAIL
echo   [ERROR] pip upgrade failed
pause
exit /b 1

:LBL_PIP_INSTALL_FAIL
echo   [ERROR] Dependency installation failed. Check your network.
pause
exit /b 1

:LBL_PIP_OK

REM --- [5/5] Configure API Key ---
echo.
echo [5/5] Configuring API Key ...
if not exist "data\settings.json" goto LBL_NEED_SETUP
findstr /C:"dashscope_api_key" data\settings.json >NUL 2>NUL
if errorlevel 1 goto LBL_NEED_SETUP
echo   data\settings.json detected
goto LBL_SETUP_OK

:LBL_NEED_SETUP
echo   First-time install: API key will be configured in Web UI.
echo   After install, run start_web.bat and open Settings.

:LBL_SETUP_OK

REM --- Done ---
echo.
echo ============================================================
echo   Installation complete!
echo ============================================================
echo.
echo What would you like to do next?
echo.
echo   [1] Start Web UI (recommended) — auto-open browser
echo   [2] Command-line mode — analyze a video directly
echo   [3] Exit — I'll explore on my own later
echo.
choice /c 123 /n /m "Choose [1/2/3]: "
if errorlevel 3 goto LBL_EXIT
if errorlevel 2 goto LBL_CLI
if errorlevel 1 goto LBL_WEB

:LBL_WEB
echo Starting Web UI...
start "" start_web.bat
goto LBL_EXIT

:LBL_CLI
echo.
echo To use CLI mode:
echo   call .venv\Scripts\activate.bat
echo   python cli.py C:\path\to\video.mp4
echo   If prompted: python setup_wizard.py --non-interactive
echo.
pause
goto LBL_EXIT

:LBL_EXIT
exit /b 0