@echo off
setlocal
cd /d "%~dp0"

echo ============================================================
echo   Building DrumBeats VR Auto Converter (Standalone Windows)
echo ============================================================
echo.

where py >nul 2>nul
if %errorlevel%==0 (
    set "PY_CMD=py -3"
) else (
    set "PY_CMD=python"
)

%PY_CMD% -c "import PyInstaller" >nul 2>nul
if errorlevel 1 (
    echo Installing PyInstaller...
    %PY_CMD% -m pip install --upgrade pyinstaller
    if errorlevel 1 (
        echo [ERROR] Failed to install PyInstaller.
        exit /b 1
    )
)

echo Cleaning previous build artifacts...
if exist "build" rmdir /s /q "build"
if exist "dist\DrumBeatsVR_Converter" rmdir /s /q "dist\DrumBeatsVR_Converter"
if exist "dist\DrumBeatsVR_Converter_Win64.zip" del /q "dist\DrumBeatsVR_Converter_Win64.zip"

echo.
echo Running PyInstaller (--onedir)...
%PY_CMD% -m PyInstaller --noconfirm --clean DrumBeatsVR_Converter.spec
if errorlevel 1 (
    echo [ERROR] PyInstaller build failed.
    exit /b 1
)

echo.
echo Preparing release folder and ZIP archive...
if not exist "dist\DrumBeatsVR_Converter\input" mkdir "dist\DrumBeatsVR_Converter\input"
if not exist "dist\DrumBeatsVR_Converter\output" mkdir "dist\DrumBeatsVR_Converter\output"
copy /y "README.md" "dist\DrumBeatsVR_Converter\README.md" >nul
if exist "GUIDE.md" copy /y "GUIDE.md" "dist\DrumBeatsVR_Converter\GUIDE.md" >nul
if exist "LICENSE" copy /y "LICENSE" "dist\DrumBeatsVR_Converter\LICENSE" >nul

powershell -NoProfile -Command "Compress-Archive -Path 'dist\DrumBeatsVR_Converter' -DestinationPath 'dist\DrumBeatsVR_Converter_Win64.zip' -Force"
if errorlevel 1 (
    echo [ERROR] Failed to create release ZIP.
    exit /b 1
)

echo.
echo ============================================================
echo   Build complete!
echo   App folder  : dist\DrumBeatsVR_Converter\DrumBeatsVR_Converter.exe
echo   Release ZIP : dist\DrumBeatsVR_Converter_Win64.zip
echo ============================================================
echo.
if /i not "%~1"=="--nopause" pause
