@echo off
chcp 65001 >nul
cd /d "%~dp0"
set "PY="
for /f "delims=" %%i in ('where pythonw 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY for /f "delims=" %%i in ('where python 2^>nul') do if not defined PY set "PY=%%i"
if not defined PY (
    echo 未找到 Python，请先安装并加入 PATH。
    pause
    exit /b 1
)
powershell -NoProfile -Command "Start-Process -FilePath '%PY%' -ArgumentList '\"%~dp0gui.py\"' -Verb RunAs"
