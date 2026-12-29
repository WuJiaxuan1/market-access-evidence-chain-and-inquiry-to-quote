$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
$runtimePython = Join-Path $env:USERPROFILE '.cache/codex-runtimes/codex-primary-runtime/dependencies/python/python.exe'
$python = Join-Path $root '.venv/Scripts/python.exe'
if (-not (Test-Path $python)) {
    if (-not (Test-Path $runtimePython)) { throw '未找到 Python 3.12，请先安装 Python 3.12。' }
    & $runtimePython -m venv (Join-Path $root '.venv')
}
$env:PYTHONPATH = Join-Path $root '.venv/Lib/site-packages'
& $runtimePython -m pip install --disable-pip-version-check --timeout 15 --retries 1 -r (Join-Path $root 'backend/requirements.txt')
if ($LASTEXITCODE -ne 0) { throw 'Python 依赖安装失败。' }
Push-Location (Join-Path $root 'frontend')
try { npm.cmd install; if ($LASTEXITCODE -ne 0) { throw '前端依赖安装失败。' } } finally { Pop-Location }
