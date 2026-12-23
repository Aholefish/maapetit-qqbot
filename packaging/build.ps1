$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $root '.venv\Scripts\python.exe'
$base = & $python -c "import sys; assert sys.version_info[:2] == (3,13); print(sys.base_prefix)"
if ($LASTEXITCODE -ne 0) { throw 'Python 3.13 environment required' }
$version = & $python -c "import runpy,sys; print(runpy.run_path(sys.argv[1])['__version__'])" (Join-Path $root 'src\maapetit_bot\__init__.py')
if (!$version -or !([IO.File]::ReadAllText((Join-Path $root 'CHANGELOG.md')).Contains("## [$version]"))) { throw 'Missing version or changelog' }
Push-Location -LiteralPath $root
try {
    & $python -m pytest -q
    if ($LASTEXITCODE -ne 0) { throw 'Tests failed; installer build stopped' }
} finally {
    Pop-Location
}
$compiler = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe", "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (!$compiler) { $compiler = (Get-Command ISCC.exe).Source }
& $compiler '/Q' "/DPythonRoot=$base" "/DAppVersion=$version" (Join-Path $root 'installer\MaaPetitQQBot.iss')
if ($LASTEXITCODE -ne 0) { throw 'Inno Setup compilation failed' }
