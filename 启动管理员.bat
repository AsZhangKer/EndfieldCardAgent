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
powershell -NoProfile -Command "$ErrorActionPreference='Stop'; try { Start-Process -FilePath '%PY%' -ArgumentList 'tools\ai_console.py' -WorkingDirectory '%~dp0' -Verb RunAs } catch { Write-Host $_.Exception.Message; exit 1 }"
if errorlevel 1 (
    echo Failed to start as administrator. Please accept the UAC prompt or right-click this file and choose Run as administrator.
    pause
)
