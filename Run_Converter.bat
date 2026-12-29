@echo off
setlocal
cd /d "%~dp0"

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 convert_songs.py %*
) else (
    where python >nul 2>nul
    if %errorlevel%==0 (
        python convert_songs.py %*
    ) else (
        echo [ERROR] Python 3 was not found. Install Python 3.10+ and run Setup.bat first.
    )
)
echo.
pause
