@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   DrumBeats VR Auto Converter - First-Time Setup
echo ============================================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY_CMD=py -3"
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        set "PY_CMD=python"
    ) else (
        echo [ERROR] Python 3 was not found on this PC.
        echo.
        echo Please install Python 3.10 or newer from:
        echo   https://www.python.org/downloads/
        echo.
        echo IMPORTANT: Check "Add python.exe to PATH" during installation,
        echo then run Setup.bat again.
        echo.
        pause
        exit /b 1
    )
)

echo Using Python:
%PY_CMD% --version
echo.
echo Installing required packages (mido, Pillow, PySide6 UI, bundled FFmpeg)...
echo.
%PY_CMD% -m pip install --upgrade -r requirements.txt
if %errorlevel% neq 0 (
    echo.
    echo [ERROR] Package installation failed. Check your internet connection and try again.
    echo.
    pause
    exit /b 1
)

if not exist "input" mkdir "input"
if not exist "output" mkdir "output"

echo.
echo ============================================================
echo   Setup complete!
echo   Double-click Launch_GUI.bat to open the app.
echo ============================================================
echo.
pause
