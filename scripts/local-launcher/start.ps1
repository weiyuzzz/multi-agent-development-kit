$ErrorActionPreference = 'Stop'
if (-not (Get-Command python -ErrorAction SilentlyContinue)) {
    Write-Error '请安装 Python 3.11 或更新版本。'
}
$root = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$previous = $env:PYTHONPATH
$encoding = $env:PYTHONIOENCODING
try {
    $env:PYTHONPATH = Join-Path $root 'src'
    $env:PYTHONIOENCODING = 'utf-8'
    & python -c "import sys,sqlite3; sys.exit(sys.version_info < (3,11))"
    if ($LASTEXITCODE -ne 0) { Write-Error '请检查 Python 3.11+ 和 SQLite 支持。' }
    & python -m madk_core.local_launcher --web-dist (Join-Path $root 'web\dist') @args
    $result = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $previous
    $env:PYTHONIOENCODING = $encoding
}
exit $result
