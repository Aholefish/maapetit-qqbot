# 开发环境安装与打包脚本（PowerShell，需在仓库根目录执行）
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent $PSScriptRoot

Set-Location $root

if (-not (Test-Path ".venv")) {
    python -m venv .venv
}
& .\.venv\Scripts\python.exe -m pip install --upgrade pip
& .\.venv\Scripts\python.exe -m pip install -r requirements.txt
if (Test-Path "requirements-dev.txt") {
    & .\.venv\Scripts\python.exe -m pip install -r requirements-dev.txt
}
& .\.venv\Scripts\python.exe -m pytest -q

Write-Host "构建 one-folder 安装目录…"
Write-Host "构建 one-folder 安装目录…"
& .\.venv\Scripts\pyinstaller.exe packaging\MaaPetitBot.spec --noconfirm --clean
Write-Host "产物：dist\MaaPetitBot\（含 MaaPetitBotCore.exe / MaaPetitBotDaemon.exe）"
Write-Host "下一步：用 Inno Setup 编译 installer\MaaPetitQQBot.iss"
