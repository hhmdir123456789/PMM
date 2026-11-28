@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [X] 还没有安装依赖，请先双击 install.bat
    pause
    exit /b 1
)
".venv\Scripts\python.exe" ui_main.py %*
if errorlevel 1 (
    echo.
    echo 启动失败，可尝试： ".venv\Scripts\python.exe" ui_main.py --selfcheck
    pause
)
