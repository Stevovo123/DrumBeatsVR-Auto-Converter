@echo off
setlocal
cd /d "%~dp0"

where pyw >nul 2>nul
if %errorlevel%==0 (
    start "" pyw -3 gui_app.py
    exit /b 0
)

where pythonw >nul 2>nul
if %errorlevel%==0 (
    start "" pythonw gui_app.py
    exit /b 0
)

where py >nul 2>nul
if %errorlevel%==0 (
    py -3 gui_app.py
    exit /b %errorlevel%
)

where python >nul 2>nul
if %errorlevel%==0 (
    python gui_app.py
    exit /b %errorlevel%
)

echo [ERROR] Python 3 was not found on this PC.
echo Please install Python 3.10+ from https://www.python.org/downloads/
echo (check "Add python.exe to PATH") and then run Setup.bat.
echo.
pause
exit /b 1
