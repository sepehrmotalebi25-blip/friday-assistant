@echo off
setlocal EnableExtensions
cd /d "%~dp0"
set "PYTHONUTF8=1"
set "PYTHONIOENCODING=utf-8"

rem Prefer a project-local environment, then reuse known sibling checkouts.
set "PYEXE="
if exist "%~dp0.venv\Scripts\pythonw.exe" set "PYEXE=%~dp0.venv\Scripts\pythonw.exe"
if not defined PYEXE if exist "%~dp0.venv\Scripts\python.exe" set "PYEXE=%~dp0.venv\Scripts\python.exe"
if not defined PYEXE if exist "%~dp0..\friday-but-very-shity\.venv\Scripts\pythonw.exe" set "PYEXE=%~dp0..\friday-but-very-shity\.venv\Scripts\pythonw.exe"
if not defined PYEXE if exist "%~dp0..\friday-but-very-shity\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\friday-but-very-shity\.venv\Scripts\python.exe"
if not defined PYEXE if exist "%~dp0..\friday\.venv\Scripts\pythonw.exe" set "PYEXE=%~dp0..\friday\.venv\Scripts\pythonw.exe"
if not defined PYEXE if exist "%~dp0..\friday\.venv\Scripts\python.exe" set "PYEXE=%~dp0..\friday\.venv\Scripts\python.exe"
if not defined PYEXE for /f "delims=" %%P in ('where pythonw.exe 2^>nul') do if not defined PYEXE set "PYEXE=%%P"
if not defined PYEXE for /f "delims=" %%P in ('where python.exe 2^>nul') do if not defined PYEXE set "PYEXE=%%P"

if not defined PYEXE (
    echo.
    echo   Python was not found. Install Python 3.11 or newer, then install requirements.txt.
    echo.
    pause
    exit /b 1
)

start "Friday" "%PYEXE%" "%~dp0main.py"
exit /b 0
