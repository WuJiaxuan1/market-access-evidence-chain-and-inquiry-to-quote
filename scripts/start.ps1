$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
& (Join-Path $PSScriptRoot 'setup.ps1')
if ($LASTEXITCODE -ne 0) { throw '运行环境准备失败。' }
$backend = Join-Path $root 'backend'
$frontend = Join-Path $root 'frontend'
$python = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$env:PYTHONPATH = Join-Path $root '.venv/Lib/site-packages'
Push-Location $backend
try { & $python manage.py migrate; if ($LASTEXITCODE -ne 0) { throw '数据库迁移失败。' }; & $python manage.py import_materials; if ($LASTEXITCODE -ne 0) { throw '资料初始化失败。' }; Start-Process -FilePath $python -ArgumentList @('manage.py','runserver','127.0.0.1:8000') -WorkingDirectory $backend -WindowStyle Hidden } finally { Pop-Location }
Push-Location $frontend
try { npm.cmd run dev -- --host 127.0.0.1 } finally { Pop-Location }
