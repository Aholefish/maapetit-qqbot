@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在完全退出插件并注销自启...
".venv\Scripts\python.exe" launcher.py quit
pause
