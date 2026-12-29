$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$python = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$env:PYTHONPATH = Join-Path $root '.venv/Lib/site-packages'
$env:PYTHONIOENCODING = 'utf-8'

Push-Location (Join-Path $root 'backend')
try {
    & $python manage.py test
    if ($LASTEXITCODE -ne 0) { throw '后端单元测试未通过。' }
    & $python manage.py run_scenario
    if ($LASTEXITCODE -ne 0) { throw '端到端场景核对未通过。' }
} finally { Pop-Location }

Push-Location (Join-Path $root 'frontend')
try {
    $env:TEMP = Join-Path $root 'frontend/.tmp-build'
    $env:TMP = $env:TEMP
    $env:TMPDIR = $env:TEMP
    New-Item -ItemType Directory -Force -Path $env:TEMP | Out-Null
    npm.cmd run build
    if ($LASTEXITCODE -ne 0) { throw '前端生产构建失败。' }
} finally { Pop-Location }
