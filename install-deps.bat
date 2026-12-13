@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

set "PYTHON_EXE=python"
if exist "..\.venv-gpu\Scripts\python.exe" set "PYTHON_EXE=..\.venv-gpu\Scripts\python.exe"
if exist ".venv-gpu\Scripts\python.exe" set "PYTHON_EXE=.venv-gpu\Scripts\python.exe"
if exist "..\.venv\Scripts\python.exe" set "PYTHON_EXE=..\.venv\Scripts\python.exe"
if exist ".venv\Scripts\python.exe" set "PYTHON_EXE=.venv\Scripts\python.exe"

echo 安装基础依赖...
if exist "..\requirements.txt" (
  "%PYTHON_EXE%" -m pip install -r "..\requirements.txt"
) else (
  "%PYTHON_EXE%" -m pip install pyautogui pydirectinput mss Pillow pyperclip PyGetWindow
)

echo.
echo 安装中文 OCR（体积较大，第一次会下载模型）...
"%PYTHON_EXE%" -m pip install paddleocr paddlepaddle
if errorlevel 1 (
  echo.
  echo 默认源失败，改用清华镜像再试一次...
  "%PYTHON_EXE%" -m pip install -i https://pypi.tuna.tsinghua.edu.cn/simple paddleocr paddlepaddle
)
if errorlevel 1 (
  echo.
  echo 还是失败：可以不管它。程序会自动改用 Windows 自带的 OCR，不需要装 PaddleOCR。
)

echo.
echo 全部完成。之后双击 start-app.bat 启动。
pause
