@echo off
setlocal EnableExtensions
cd /d "%~dp0.."

set "PYEXE="
rem Prefer the same sibling virtual environments used by the launchers/tests.
if exist "%~dp0..\..\friday-but-very-shity\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\..\friday-but-very-shity\.venv\Scripts\python.exe"
if not defined PYEXE if exist "%~dp0..\..\friday\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\..\friday\.venv\Scripts\python.exe"
if not defined PYEXE if exist "%~dp0..\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\.venv\Scripts\python.exe"
if not defined PYEXE for /f "delims=" %%P in ('where python.exe 2^>nul') do if not defined PYEXE set "PYEXE=%%P"
if not defined PYEXE (
    echo Python was not found. Install Python 3.11-3.13 first.
    exit /b 1
)

"%PYEXE%" -c "import sys; raise SystemExit(0 if (3, 11) <= sys.version_info[:2] <= (3, 13) else 1)"
if errorlevel 1 (
    echo Friday builds require Python 3.11, 3.12 or 3.13.
    echo Selected interpreter: %PYEXE%
    exit /b 1
)

echo Using %PYEXE%
"%PYEXE%" -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
    echo Installing PyInstaller...
    "%PYEXE%" -m pip install pyinstaller
    if errorlevel 1 exit /b 1
)

"%PYEXE%" -c "import piper_tts, PySide6, openwakeword, onnxruntime, faster_whisper, scipy" >nul 2>&1
if errorlevel 1 (
    echo A required runtime package is missing from the selected Python environment.
    echo Run: "%PYEXE%" -m pip install -r requirements.txt
    exit /b 1
)

echo Building Friday...
"%PYEXE%" -m PyInstaller --noconfirm --clean "build\friday.spec"
if errorlevel 1 (
    echo.
    echo Build failed. See the messages above.
    exit /b 1
)

if not exist "dist\Friday\Friday.exe" (
    echo Build finished but dist\Friday\Friday.exe was not created.
    exit /b 1
)

echo.
echo Built: %CD%\dist\Friday\Friday.exe
echo Next: compile installer\friday.iss with Inno Setup to make the installer.
exit /b 0
