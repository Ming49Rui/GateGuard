param(
    [ValidateSet('verified', 'offline')][string]$Mode = 'verified',
    [int]$Port = 5001
)
$ErrorActionPreference = 'Stop'
$repoRoot = Split-Path $PSScriptRoot -Parent
$pythonExe = Join-Path $repoRoot '.venv\Scripts\python.exe'
if (-not (Test-Path -LiteralPath $pythonExe)) {
    throw 'Create a Python 3.12+ virtual environment first: py -3.12 -m venv .venv; .\.venv\Scripts\python.exe -m pip install -e .'
}
$env:PYTHONPATH = Join-Path $repoRoot 'src'
$env:PYTHONUTF8 = '1'
Set-Location -LiteralPath $repoRoot
if ($Mode -eq 'offline') {
    $demoOutput = Join-Path $repoRoot ('artifacts\demo-' + [guid]::NewGuid().ToString('N').Substring(0, 8))
    & $pythonExe -m gateguard demo --out $demoOutput --serve --port $Port
} else {
    $runPath = Join-Path $repoRoot 'artifacts\linux-acceptance'
    if (-not (Test-Path -LiteralPath (Join-Path $runPath 'acceptance.json'))) {
        throw 'Real acceptance evidence is missing. Use -Mode offline for a labelled offline demo, or copy the Linux run package to artifacts\linux-acceptance.'
    }
    & $pythonExe -m gateguard web serve --run $runPath --profile (Join-Path $runPath 'profile.json') --port $Port
}
exit $LASTEXITCODE
