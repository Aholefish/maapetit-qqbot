@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ============================================
echo   MaaPetit QQ 助手 - 环境自检
echo ============================================
".venv\Scripts\python.exe" launcher.py doctor
echo.
pause
