@echo off
chcp 65001 >nul
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    echo [X] 还没有安装依赖，请先双击 install.bat
    pause
    exit /b 1
)
echo 正在启动 Web API ...
echo   主页： http://127.0.0.1:8000/
echo   文档： http://127.0.0.1:8000/docs
echo   停止： Ctrl+C
echo.
".venv\Scripts\python.exe" -m uvicorn web_api:app --host 127.0.0.1 --port 8000
pause
