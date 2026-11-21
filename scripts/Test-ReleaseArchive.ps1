#requires -Version 7.0
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Compress-Release.ps1')
# Focused binary/cleanup checks require no Docker and never touch real releases.
$testRoot = Join-Path $FsmProjectRoot ('.tmp/compression-' + [Guid]::NewGuid().ToString('N'))
New-Item -ItemType Directory -Path $testRoot | Out-Null
$testRoot = Assert-ReleaseDirectory $testRoot (Join-Path $FsmProjectRoot '.tmp')
$payload = [System.Security.Cryptography.RandomNumberGenerator]::GetBytes(131071)
$testTar = Join-Path $testRoot 'roundtrip.tar'
[System.IO.File]::WriteAllBytes($testTar, $payload)
$result = Compress-FsmArchive $testTar $testRoot $false
if (Test-Path -LiteralPath $testTar) { throw 'Successful compression did not remove the intermediate tar.' }
$gzipInput = $decoded = $memory = $null
try {
    $gzipInput = [System.IO.File]::OpenRead($result.archive_path)
    $decoded = [System.IO.Compression.GZipStream]::new($gzipInput, [System.IO.Compression.CompressionMode]::Decompress, $true)
    $memory = [System.IO.MemoryStream]::new()
    $decoded.CopyTo($memory)
    $originalHash = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($payload))
    $roundtripHash = [Convert]::ToHexString([System.Security.Cryptography.SHA256]::HashData($memory.ToArray()))
    if ($originalHash -cne $roundtripHash) { throw 'Binary gzip roundtrip differs from source.' }
}
finally {
    try { if ($decoded) { $decoded.Dispose() } }
    finally {
        try { if ($gzipInput) { $gzipInput.Dispose() } }
        finally { if ($memory) { $memory.Dispose() } }
    }
}
$retainedTar = Join-Path $testRoot 'retained.tar'
[System.IO.File]::WriteAllBytes($retainedTar, $payload)
$kept = Compress-FsmArchive $retainedTar $testRoot $true
if (!(Test-Path -LiteralPath $retainedTar)) { throw 'KeepSource unexpectedly removed the tar.' }
$expectedFailure = $false
try { [void](Compress-FsmArchive $retainedTar $testRoot $false) }
catch { $expectedFailure = $true }
if (!$expectedFailure -or !(Test-Path -LiteralPath $retainedTar)) { throw 'Collision did not fail while preserving source.' }
if ((Get-FileHash -LiteralPath $kept.archive_path).Hash.ToLowerInvariant() -cne $kept.sha256) { throw 'Collision overwrote the existing archive.' }
$lockedTar = Join-Path $testRoot 'locked.tar'
[System.IO.File]::WriteAllBytes($lockedTar, $payload)
$lock = [System.IO.File]::Open($lockedTar, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
$expectedFailure = $false
try {
    try { [void](Compress-FsmArchive $lockedTar $testRoot $false) }
    catch { $expectedFailure = $true }
}
finally { $lock.Dispose() }
if (!$expectedFailure -or !(Test-Path -LiteralPath $lockedTar)) { throw 'Read failure did not preserve source.' }
# Successful exclusive reopen proves the helper disposed its retained-source stream.
$exclusive = [System.IO.File]::Open($retainedTar, [System.IO.FileMode]::Open, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
$exclusive.Dispose()
Write-Host "PASS: binary roundtrip, checksum, stream disposal, success cleanup, KeepSource and failure preservation. Evidence: $testRoot"
