@echo off
chcp 936 >nul
cd /d "%~dp0"
echo 正在以管理员身份启动天空陪聊台……
powershell -NoProfile -ExecutionPolicy Bypass -Command "Start-Process -FilePath '%~dp0start-app.bat' -Verb RunAs"
if errorlevel 1 (
  echo.
  echo 提权被拒绝或在 UAC 窗口点了否。可以右键这个文件，选「以管理员身份运行」。
  pause
)
