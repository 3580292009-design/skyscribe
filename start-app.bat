@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist "..\.venv-gpu\Scripts\python.exe" set "PYTHON_EXE=..\.venv-gpu\Scripts\python.exe"
if exist ".venv-gpu\Scripts\python.exe" set "PYTHON_EXE=.venv-gpu\Scripts\python.exe"
if exist "..\.venv\Scripts\python.exe" set "PYTHON_EXE=..\.venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"

echo.
echo   Sky Companion 天空陪聊台
echo   ------------------------------
echo   正在启动本地网页服务...
echo.

"%PYTHON_EXE%" app.py %*

echo.
echo 服务已退出。
pause
