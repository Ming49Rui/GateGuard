# Display only the initial secrets generated on this Windows account.
param([switch]$CheckOnly)
$ErrorActionPreference = 'Stop'
$base = Join-Path $PSScriptRoot '..\..\.gateguard'
foreach ($name in @('admin', 'operator')) {
    $file = Join-Path $base "$name.dpapi"
    $secret = ConvertTo-SecureString (Get-Content -LiteralPath $file -Raw).Trim()
    if ($CheckOnly) {
        if ($secret.Length -lt 10) { throw 'Invalid initial credential' }
        $secret.Dispose()
        Write-Output "$name OK"
        continue
    }
    $credential = [PSCredential]::new($name, $secret)
    Write-Host "$name  $($credential.GetNetworkCredential().Password)"
    $secret.Dispose()
}
