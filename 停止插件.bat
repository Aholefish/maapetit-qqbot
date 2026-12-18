@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo 正在停止机器人（守护与自启保留，下次开 MaaPetit 自动恢复）...
".venv\Scripts\python.exe" launcher.py stop
pause
