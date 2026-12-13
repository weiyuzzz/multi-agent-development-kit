$oldPath = $env:PYTHONPATH
$oldEncoding = $env:PYTHONIOENCODING
try {
    $env:PYTHONIOENCODING = 'utf-8'
    $env:PYTHONPATH = (Resolve-Path (Join-Path $PSScriptRoot '..\..\src')).Path
    & python -m madk_core.windows_monitor @args
    $result = $LASTEXITCODE
} finally {
    $env:PYTHONPATH = $oldPath
    $env:PYTHONIOENCODING = $oldEncoding
}
exit $result
