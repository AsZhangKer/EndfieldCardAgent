@echo off
cd /d "%~dp0"
set "PY=%LOCALAPPDATA%\Python\bin\pythonw.exe"
if not exist "%PY%" set "PY="
if not defined PY for /f "delims=" %%i in ('where pythonw 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY (
    echo Python not found. Please install Python and add it to PATH.
    pause
    exit /b 1
)
start "" "%PY%" "%~dp0tools\debug_window.py"
