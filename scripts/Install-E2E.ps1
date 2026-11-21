#requires -Version 7.0
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Enter-Dev.ps1')
Push-Location $FsmProjectRoot
try {
    node ./frontend/node_modules/playwright/cli.js install chromium
    if ($LASTEXITCODE -ne 0) { throw 'Chromium installation failed' }
}
finally { Pop-Location }
