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
echo ============ 环境自检 ============
echo 本程序用的解释器: %PYTHON_EXE%
"%PYTHON_EXE%" -c "import sys;print('  ',sys.executable);print('   Python',sys.version.split(' ')[0])"
if errorlevel 1 goto nopython

echo.
echo [基础依赖]
"%PYTHON_EXE%" -c "import mss,PIL;print('   mss + Pillow 正常')"
if errorlevel 1 echo    缺少 mss / Pillow，请运行 install-deps.bat
"%PYTHON_EXE%" -c "import pygetwindow,pyperclip;print('   pygetwindow + pyperclip 正常')"
if errorlevel 1 echo    缺少 pygetwindow / pyperclip，请运行 install-deps.bat

echo.
echo [OCR]
"%PYTHON_EXE%" -c "import paddleocr;print('   paddleocr 正常，版本',paddleocr.__version__)"
if errorlevel 1 goto noocr
"%PYTHON_EXE%" -c "import paddle;print('   paddlepaddle 正常，版本',paddle.__version__)"
if errorlevel 1 goto noocr
goto window

:noocr
echo    OCR 不可用 —— 这就是网页上 No OCR engine installed 的原因。
echo    常见原因：只装了 paddleocr 没装 paddlepaddle，或者装到了另一个 Python 里。
echo    必须装进上面显示的那个解释器。
echo    也可以不装：程序会自动用 Windows 自带的 OCR（免安装）。
echo.
choice /c YN /m "现在就装 PaddleOCR / PaddlePaddle（约 100-300 MB）"
if errorlevel 2 goto window
"%PYTHON_EXE%" -m pip install -U pip
"%PYTHON_EXE%" -m pip install "paddlepaddle>=2.6.0" "paddleocr>=2.7.0"
echo.
echo 装完再检查一次：
"%PYTHON_EXE%" -c "import paddleocr,paddle;print('   OK',paddleocr.__version__,paddle.__version__)"

:window
echo.
echo [游戏窗口]
"%PYTHON_EXE%" -c "import pygetwindow as gw;ts=[w.title for w in gw.getAllWindows() if w.title.strip()];print('   possible windows:');[print('   -',t) for t in ts if ('Sky' in t or 'sky' in t)]"
echo.
echo 自检结束。如果 OCR 显示正常，重启 start-app.bat 再点「读取屏幕」。
pause
exit /b 0

:nopython
echo.
echo 没找到可用的 Python 3.10+。请先安装 Python，并在安装时勾选 Add python.exe to PATH。
pause
exit /b 1
