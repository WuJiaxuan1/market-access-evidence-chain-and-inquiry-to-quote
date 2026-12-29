$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$env:PYTHONPATH = Join-Path $root '.venv/Lib/site-packages'
Push-Location (Join-Path $root 'backend')
try { & $python manage.py import_materials @args; if ($LASTEXITCODE -ne 0) { throw '资料导入失败。' } } finally { Pop-Location }

