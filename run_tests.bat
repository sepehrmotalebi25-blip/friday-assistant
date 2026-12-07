@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"
set "PYEXE="
if exist "%~dp0.venv\Scripts\python.exe" set "PYEXE=%~dp0.venv\Scripts\python.exe"
if not defined PYEXE if exist "%~dp0..\friday-but-very-shity\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\friday-but-very-shity\.venv\Scripts\python.exe"
if not defined PYEXE if exist "%~dp0..\friday\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\friday\.venv\Scripts\python.exe"
if not defined PYEXE for /f "delims=" %%P in ('where python.exe 2^>nul') do if not defined PYEXE set "PYEXE=%%P"
if not defined PYEXE (
    echo Python was not found.
    pause
    exit /b 1
)
echo Running Friday tests with: %PYEXE%
"%PYEXE%" -m unittest discover -s tests -v
echo.
echo Test run finished with code %ERRORLEVEL%.
pause
