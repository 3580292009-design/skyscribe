@echo off
chcp 936 >nul
setlocal EnableExtensions
cd /d "%~dp0"

set "TARGET=%LOCALAPPDATA%\SkyCompanion"
if not defined LOCALAPPDATA set "TARGET=%USERPROFILE%\SkyCompanion"

echo ==================================================
echo    天空陪聊台  Sky Companion   安装程序
echo ==================================================
echo.
echo  安装位置（默认，直接回车即可）：
echo    %TARGET%
echo  想换位置就输入别的完整路径，比如 D:\SkyCompanion
echo.
set "USERDIR="
set /p "USERDIR=路径 > "
if defined USERDIR set "TARGET=%USERDIR%"
rem 去掉误粘上的引号
set "TARGET=%TARGET:"=%"

if exist "%TARGET%" goto target_ok
mkdir "%TARGET%" 2>nul
if exist "%TARGET%" goto target_ok

echo.
echo   这个路径建不出来：%TARGET%
echo   可能没权限，或路径里有不允许的字符。改用个人目录下的备用位置...
set "TARGET=%USERPROFILE%\SkyCompanion"
if exist "%TARGET%" goto target_ok
mkdir "%TARGET%" 2>nul
if exist "%TARGET%" goto target_ok
echo   还是不行，最后试一下桌面...
set "TARGET=%USERPROFILE%\Desktop\SkyCompanion"
if exist "%TARGET%" goto target_ok
mkdir "%TARGET%" 2>nul
if exist "%TARGET%" goto target_ok
goto mkfail

:target_ok
echo.
echo   正在复制程序文件...
xcopy "payload" "%TARGET%\" /e /y /i /q >nul
if not exist "%TARGET%\app.py" goto copyfail
if not exist "%TARGET%\ball.py" goto copyfail
if not exist "%TARGET%\以管理员身份运行.bat" goto copyfail
if not exist "%TARGET%\web\index.html" goto copyfail
if not exist "%TARGET%\sky-mcp-server.py" goto copyfail
echo   文件已复制到 %TARGET%

goto after_copy

:copyfail
echo.
echo   [!] 文件复制不全或没复制进去（比如缺 ball.py）。
echo       先确认压缩包完整、并且已经解压到硬盘上再运行安装；
echo       如果之前装过，先关掉那个黑窗口，或重启后再装一次。
pause
exit /b 1

:after_copy
echo.
echo [1/3] 检查 Python...
set "PY="
for /f "delims=" %%i in ('where python 2^>nul') do (
  if not defined PY set "PY=%%i"
)
if not defined PY goto nopy

"%PY%" -c "import sys" >nul 2>nul
if errorlevel 1 goto badpy
echo   找到：%PY%
goto deps

:nopy
echo   [!] 没有找到 python 命令。
echo       请先安装 Python 3.10 或更新版本，安装时勾选 "Add python.exe to PATH"，
echo       装完重新运行本安装程序。
goto deps

:badpy
echo   [!] 这个 python 不能正常执行，可能是微软商店的占位程序。
echo       请安装一次官方 Python 并勾选 Add python.exe to PATH。
set "PY="

:deps
echo.
echo [2/3] 运行依赖（pyautogui / mss / Pillow 等）
echo   需要联网，通常 1-3 分钟。之后也可以双击 install-deps.bat 补装。
set "ASKDEP=Y"
set /p "ASKDEP=现在安装吗，不用装就输 N (Y/N) > "
if /i "%ASKDEP%"=="N" goto shortcut
call "%TARGET%\install-deps.bat"
goto shortcut

:shortcut
echo.
echo [3/3] 创建桌面快捷方式...
powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws=New-Object -ComObject WScript.Shell;$p=Join-Path $env:USERPROFILE 'Desktop\天空陪聊台.lnk';$s=$ws.CreateShortcut($p);$s.TargetPath='%TARGET%\以管理员身份运行.bat';$s.WorkingDirectory='%TARGET%';$s.IconLocation='%SystemRoot%\System32\imageres.dll,109';$s.Save()" >nul 2>nul
if exist "%USERPROFILE%\Desktop\天空陪聊台.lnk" echo   完成：桌面已生成「天空陪聊台」
if not exist "%USERPROFILE%\Desktop\天空陪聊台.lnk" echo   快捷方式没建成，可直接双击 %TARGET%\start-app.bat

echo.
echo ==================================================
echo  安装完成
echo  启动：桌面「天空陪聊台」，或 %TARGET%\start-app.bat
echo  网页：http://127.0.0.1:8765
echo ==================================================
echo.
set "RUNNOW=Y"
set /p "RUNNOW=现在启动吗，不启动就输 N (Y/N) > "
if /i "%RUNNOW%"=="N" goto finish
start "" "%TARGET%\start-app.bat"

:finish
echo.
echo 提示：装好之后，原来那些压缩包和解压出来的文件夹都可以删掉，
echo       程序需要的 sky-mcp-server.py 已经复制进 %TARGET%。
pause
exit /b 0

:mkfail
echo.
echo 无法创建目录，请换个路径再试。
pause
exit /b 1
