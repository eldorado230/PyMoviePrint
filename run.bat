@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PY=python"
if exist ".venv\Scripts\python.exe" set "PY=.venv\Scripts\python.exe"
"%PY%" --version || goto fail
where ffmpeg.exe >nul 2>&1 || (echo FFmpeg is missing from PATH. & goto fail)
where ffprobe.exe >nul 2>&1 || (echo FFprobe is missing from PATH. & goto fail)
where ffplay.exe >nul 2>&1 || echo FFplay is missing. Audio playback will be unavailable.

call :imports 2>nul
if errorlevel 1 (
    if /i "%~1"=="--check" (
        call :imports
        exit /b 1
    )
    echo Installing PyMoviePrint dependencies...
    "%PY%" -m pip install -r requirements.txt || goto fail
    call :imports || goto fail
)
if /i "%~1"=="--check" (
    echo PyMoviePrint dependencies OK.
    exit /b 0
)
"%PY%" movieprint_gui.py || goto fail
exit /b 0

:imports
"%PY%" -B -c "import cv2, numpy, customtkinter, tkinterdnd2; from PIL import Image, ImageTk; from scenedetect import open_video, SceneManager, FrameTimecode, StatsManager"
exit /b %errorlevel%

:fail
echo PyMoviePrint could not start. Check the messages above.
if /i not "%~1"=="--check" pause
exit /b 1
