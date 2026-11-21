#requires -Version 7.0
param([Parameter(ValueFromRemainingArguments = $true)][string[]]$PlaywrightArguments)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Enter-Dev.ps1')
Push-Location $FsmProjectRoot
$children = [System.Collections.Generic.List[System.Diagnostics.Process]]::new()
$listeners = [System.Collections.Generic.List[System.Net.Sockets.TcpListener]]::new()
try {
    $ports = @{
        FSM_E2E_HTTP_PORT = 18765; FSM_E2E_HTTPS_PORT = 18766
        FSM_E2E_API_PORT = 18767; FSM_E2E_PROVIDER_PORT = 18768
        FSM_E2E_SECURE_API_PORT = 18769
    }
    $used = [System.Collections.Generic.HashSet[int]]::new()
    foreach ($name in $ports.Keys) {
        $value = [Environment]::GetEnvironmentVariable($name, 'Process')
        $port = if ($value) { [int]$value } else { $ports[$name] }
        if ($port -lt 1024 -or $port -gt 65535 -or !$used.Add($port)) { throw "Invalid or duplicate E2E port: $name" }
        [Environment]::SetEnvironmentVariable($name, [string]$port, 'Process')
        $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $port)
        $listener.Server.ExclusiveAddressUse = $true
        $listener.Start() # Fail before touching any existing service.
        $listeners.Add($listener)
    }
    $runId = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
    $env:FSM_E2E_RUN_DIR = Join-Path $FsmProjectRoot ".tmp/e2e/$runId"
    $env:FSM_E2E_ARTIFACT_DIR = Join-Path $FsmProjectRoot ".artifacts/e2e/$runId"
    $env:FSM_E2E_DIST = Join-Path $env:FSM_E2E_ARTIFACT_DIR 'site'
    $env:FSM_E2E_KEY = 'dummy-e2e-provider-key-not-secret'
    New-Item -ItemType Directory -Force $env:FSM_E2E_RUN_DIR, $env:FSM_E2E_ARTIFACT_DIR | Out-Null
    # Verify resolved paths before Vite/Playwright can empty any output directory.
    foreach ($candidate in @($env:FSM_E2E_RUN_DIR, $env:FSM_E2E_ARTIFACT_DIR)) {
        $resolved = (Resolve-Path -LiteralPath $candidate).Path
        if (!$resolved.StartsWith($FsmProjectRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
            throw 'E2E output directory resolves outside the project'
        }
        $ancestor = Get-Item -LiteralPath $resolved
        while ($ancestor.FullName -ne $FsmProjectRoot) {
            if ($ancestor.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { throw 'E2E output may not traverse directory links' }
            $ancestor = $ancestor.Parent
        }
    }
    Write-Host "E2E artifacts: $env:FSM_E2E_ARTIFACT_DIR"
    uv sync --locked --group dev
    if ($LASTEXITCODE -ne 0) { throw 'E2E Python dependencies unavailable' }
    npm --prefix frontend run build -- --outDir $env:FSM_E2E_DIST
    if ($LASTEXITCODE -ne 0) { throw 'E2E production build failed' }

    # Ephemeral self-signed certificate: no OpenSSL, certificate store or trust changes.
    $rsa = [System.Security.Cryptography.RSA]::Create(2048)
    $certificate = $null
    try {
        $request = [System.Security.Cryptography.X509Certificates.CertificateRequest]::new(
            'CN=localhost', $rsa, [System.Security.Cryptography.HashAlgorithmName]::SHA256,
            [System.Security.Cryptography.RSASignaturePadding]::Pkcs1)
        $san = [System.Security.Cryptography.X509Certificates.SubjectAlternativeNameBuilder]::new()
        $san.AddIpAddress([System.Net.IPAddress]::Loopback)
        $san.AddDnsName('localhost')
        $request.CertificateExtensions.Add($san.Build())
        $certificate = $request.CreateSelfSigned([DateTimeOffset]::UtcNow.AddMinutes(-5), [DateTimeOffset]::UtcNow.AddDays(1))
        [System.IO.File]::WriteAllText((Join-Path $env:FSM_E2E_RUN_DIR 'localhost.pem'), $certificate.ExportCertificatePem())
        [System.IO.File]::WriteAllText((Join-Path $env:FSM_E2E_RUN_DIR 'localhost.key'), $rsa.ExportPkcs8PrivateKeyPem())
    }
    finally {
        if ($certificate) { $certificate.Dispose() }
        $rsa.Dispose()
    }
    foreach ($listener in $listeners) { $listener.Stop() }
    $listeners.Clear()

    $fixture = Start-Process -FilePath (Get-Command uv).Source -ArgumentList @('run', '--locked', 'python', '-m', 'backend.tests.e2e_server') -WorkingDirectory $FsmProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $env:FSM_E2E_ARTIFACT_DIR 'api.stdout.log') -RedirectStandardError (Join-Path $env:FSM_E2E_ARTIFACT_DIR 'api.stderr.log')
    $children.Add($fixture)
    $web = Start-Process -FilePath (Get-Command node).Source -ArgumentList @('scripts/e2e-web.mjs') -WorkingDirectory $FsmProjectRoot -WindowStyle Hidden -PassThru -RedirectStandardOutput (Join-Path $env:FSM_E2E_ARTIFACT_DIR 'web.stdout.log') -RedirectStandardError (Join-Path $env:FSM_E2E_ARTIFACT_DIR 'web.stderr.log')
    $children.Add($web)
    $pending = [System.Collections.Generic.List[string]]::new()
    $pending.Add("http://127.0.0.1:$env:FSM_E2E_HTTP_PORT/api/health")
    $pending.Add("https://127.0.0.1:$env:FSM_E2E_HTTPS_PORT/api/health")
    $pending.Add("http://127.0.0.1:$env:FSM_E2E_PROVIDER_PORT/health")
    $deadline = [DateTime]::UtcNow.AddSeconds(30)
    while ($pending.Count -gt 0) {
        foreach ($child in $children) {
            if ($child.HasExited) { throw "E2E server exited early; inspect $env:FSM_E2E_ARTIFACT_DIR" }
        }
        if ([DateTime]::UtcNow -gt $deadline) { throw "E2E readiness timed out: $pending" }
        foreach ($url in $pending.ToArray()) {
            try {
                if ($url.StartsWith('https:')) {
                    node ./scripts/e2e-health.mjs
                    if ($LASTEXITCODE -eq 0) { [void]$pending.Remove($url) }
                } else {
                    $health = Invoke-RestMethod $url -TimeoutSec 2 -NoProxy
                    if ($health.status -eq 'ok') { [void]$pending.Remove($url) }
                }
            } catch { Write-Verbose "Waiting for $url" }
        }
        if ($pending.Count -gt 0) { Start-Sleep -Milliseconds 100 }
    }
    node ./frontend/node_modules/playwright/cli.js test --config frontend/playwright.config.ts @PlaywrightArguments
    if ($LASTEXITCODE -ne 0) { throw "E2E tests failed; inspect $env:FSM_E2E_ARTIFACT_DIR" }
}
finally {
    $cleanupErrors = [System.Collections.Generic.List[string]]::new()
    try {
        foreach ($listener in $listeners) {
            try { $listener.Stop() } catch { $cleanupErrors.Add($_.Exception.Message) }
        }
        foreach ($child in $children) {
            try {
                if (!$child.HasExited) {
                    try { $child.Kill($true) }
                    catch { if (!$child.HasExited) { throw } }
                    if (!$child.WaitForExit(5000)) { throw "E2E child $($child.Id) did not exit" }
                }
            } catch { $cleanupErrors.Add($_.Exception.Message) }
            finally {
                try { $child.Dispose() } catch { $cleanupErrors.Add($_.Exception.Message) }
            }
        }
    } finally { Pop-Location }
    if ($cleanupErrors.Count) { throw "E2E cleanup failed: $($cleanupErrors -join '; ')" }
}
