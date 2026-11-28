@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo.
echo ============================================================
echo    PMM 个人记忆体 - 一键安装
echo ============================================================
echo.

rem ---------- 1. 找 Python 3.10+ ----------
set "PY="

where py >nul 2>nul
if errorlevel 1 goto :try_python
py -3 -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 goto :try_python
set "PY=py -3"
goto :have_python

:try_python
where python >nul 2>nul
if errorlevel 1 goto :nopy
python -c "import sys;raise SystemExit(0 if sys.version_info>=(3,10) else 1)" >nul 2>nul
if errorlevel 1 goto :oldpy
set "PY=python"
goto :have_python

:nopy
echo [X] 没有找到 Python。
echo.
echo     请先安装 Python 3.10 或更高版本： https://www.python.org/downloads/
echo     安装时务必勾选 "Add Python to PATH"。
echo.
pause
exit /b 1

:oldpy
echo [X] 找到了 Python，但版本低于 3.10。
echo.
echo     请升级到 3.10 或更高版本后重试。
echo.
pause
exit /b 1

:have_python
for /f "tokens=2" %%v in ('%PY% --version') do set "PYVER=%%v"
echo [1/4] 找到 Python %PYVER%

rem ---------- 2. 建虚拟环境 ----------
if exist ".venv\Scripts\python.exe" goto :venv_ok
echo [2/4] 正在创建虚拟环境 .venv ...
%PY% -m venv .venv
if errorlevel 1 goto :venv_fail
goto :venv_ok

:venv_fail
echo [X] 创建虚拟环境失败。
pause
exit /b 1

:venv_ok
set "VPY=.venv\Scripts\python.exe"
if not exist "%VPY%" goto :venv_fail
echo [2/4] 虚拟环境就绪：.venv

rem ---------- 3. 安装依赖 ----------
echo [3/4] 正在安装依赖，首次可能较慢，请耐心等待 ...
"%VPY%" -m pip install --upgrade pip --quiet --disable-pip-version-check
if exist "requirements.txt" goto :install_req
"%VPY%" -m pip install PySide6 fastapi uvicorn pydantic --disable-pip-version-check
goto :after_pip

:install_req
"%VPY%" -m pip install -r requirements.txt --disable-pip-version-check

:after_pip
if errorlevel 1 goto :pip_fail
goto :deps_ok

:pip_fail
echo.
echo [X] 依赖安装失败。常见原因：
echo     1. 网络问题，可换国内镜像后重试：
echo        "%VPY%" -m pip install -r requirements.txt -i https://pypi.tuna.tsinghua.edu.cn/simple
echo     2. 权限问题，换一个非系统盘目录再试。
echo.
pause
exit /b 1

:deps_ok
echo [3/4] 依赖安装完成

rem ---------- 4. 准备示例数据 ----------
if exist "pmm.db" goto :keep_db
if exist "demo.db" goto :copy_demo
echo [4/4] 未找到 demo.db，首次启动会创建空库
goto :done

:copy_demo
copy /y "demo.db" "pmm.db" >nul
echo [4/4] 已载入示例数据：张建国一家的故事
goto :done

:keep_db
echo [4/4] 检测到已有 pmm.db，保留你的数据不做覆盖

:done
echo.
echo ============================================================
echo    安装完成
echo ============================================================
echo.
echo   启动桌面端：      run.bat
echo   启动 Web API：    run_api.bat
echo   命令行：          .venv\Scripts\python.exe cli.py --help
echo.
echo   首次启动桌面端会要求设置一个本地主密码，至少 6 位。
echo   忘记密码：删除 data\pmm_auth.json 后重新启动即可重设。
echo.
pause
exit /b 0
