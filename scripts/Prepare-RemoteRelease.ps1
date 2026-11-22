#requires -Version 7.0
<#
Prepare Linux/amd64 release inputs without running Docker locally. Frontend
compilation and wheel downloads happen here; the server only packages them.
Existing inputs are never overwritten, including a previous partial run.
#>
[CmdletBinding()]
param()
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Enter-Dev.ps1')
Push-Location $FsmProjectRoot
$savedPipCache = $env:PIP_CACHE_DIR
$savedPipVersionCheck = $env:PIP_DISABLE_PIP_VERSION_CHECK
$inputRoot = Join-Path $FsmProjectRoot '.artifacts/release-inputs'

function Assert-InputPath([string]$Directory) {
    $resolved = (Resolve-Path -LiteralPath $Directory).Path
    if (!$resolved.StartsWith($FsmProjectRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Remote release inputs must remain inside the project.'
    }
    $entry = Get-Item -LiteralPath $resolved
    while ($entry.FullName -ne $FsmProjectRoot) {
        if ($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) {
            throw 'Remote release inputs may not traverse directory links.'
        }
        $entry = $entry.Parent
    }
    return $resolved
}

try {
    [void](Assert-InputPath (Join-Path $FsmProjectRoot '.artifacts'))
    if (Test-Path -LiteralPath $inputRoot) {
        throw 'release-inputs already exists. Preserve or remove that exact prior run before preparing a new release; no files were overwritten.'
    }
    # New-Item without -Force also rejects another process winning this path.
    New-Item -ItemType Directory -Path $inputRoot | Out-Null
    $inputRoot = Assert-InputPath $inputRoot
    $webRoot = Join-Path $inputRoot 'web'
    $wheelRoot = Join-Path $inputRoot 'wheels'
    New-Item -ItemType Directory -Path $webRoot, $wheelRoot | Out-Null
    $requirements = Join-Path $inputRoot 'requirements.txt'
    $env:PIP_CACHE_DIR = Join-Path $FsmProjectRoot '.cache/pip'
    $env:PIP_DISABLE_PIP_VERSION_CHECK = '1'
    New-Item -ItemType Directory -Force $env:PIP_CACHE_DIR | Out-Null
    [void](Assert-InputPath $env:PIP_CACHE_DIR)

    Write-Host 'Compiling the production frontend natively; no Docker command is used.'
    npm --prefix frontend run build -- --outDir $webRoot
    if ($LASTEXITCODE -ne 0) { throw 'Native frontend build failed; partial inputs were retained.' }
    if (!(Test-Path -LiteralPath (Join-Path $webRoot 'index.html') -PathType Leaf)) {
        throw 'Frontend output has no index.html.'
    }

    # Keep hashes and original environment markers from the authoritative lock.
    # Do not emit index credentials, local paths or the non-package project.
    uv export --locked --no-dev --no-emit-project --no-header --no-annotate --format requirements.txt --output-file $requirements --quiet
    if ($LASTEXITCODE -ne 0) { throw 'Locked production dependency export failed.' }
    if (!(Select-String -LiteralPath $requirements -Pattern '--hash=sha256:' -Quiet)) {
        throw 'The exported dependency set is missing hashes.'
    }
    Write-Host 'Downloading CPython 3.12 Linux/amd64 binary wheels with locked hashes.'
    uv run --locked --with pip python -m pip download --platform manylinux2014_x86_64 --python-version 312 --implementation cp --abi cp312 --only-binary=:all: --require-hashes --dest $wheelRoot --requirement $requirements --disable-pip-version-check
    if ($LASTEXITCODE -ne 0) { throw 'Linux wheel download failed. No source compilation or dependency substitution is allowed.' }
    $wheels = @(Get-ChildItem -LiteralPath $wheelRoot -File)
    if (!$wheels.Count -or @($wheels | Where-Object Extension -NE '.whl').Count) {
        throw 'Wheelhouse must contain only binary wheel files.'
    }
    uv run --locked python scripts/Prepare-CodexBinary.py
    if ($LASTEXITCODE -ne 0) { throw 'Pinned Codex executable preparation failed.' }

    $files = @(Get-ChildItem -LiteralPath $inputRoot -Recurse -File | Sort-Object FullName | ForEach-Object {
        if ($_.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { throw 'Release files may not be links.' }
        [ordered]@{
            path = [System.IO.Path]::GetRelativePath($inputRoot, $_.FullName).Replace('\', '/')
            size_bytes = $_.Length
            sha256 = (Get-FileHash -LiteralPath $_.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        }
    })
    $manifest = [ordered]@{
        prepared_at = [DateTimeOffset]::UtcNow.ToString('o')
        platform = 'linux/amd64'
        python = '3.12'
        local_docker_used = $false
        remote_build_verified = $false
        source_lock_sha256 = (Get-FileHash -LiteralPath (Join-Path $FsmProjectRoot 'uv.lock') -Algorithm SHA256).Hash.ToLowerInvariant()
        frontend_lock_sha256 = (Get-FileHash -LiteralPath (Join-Path $FsmProjectRoot 'frontend/package-lock.json') -Algorithm SHA256).Hash.ToLowerInvariant()
        files = $files
    }
    $manifestPath = Join-Path $inputRoot 'manifest.json'
    [System.IO.File]::WriteAllText($manifestPath, ($manifest | ConvertTo-Json -Depth 10), [System.Text.UTF8Encoding]::new($false))
    Write-Host "Native inputs prepared: $inputRoot"
    Write-Host "Manifest: $manifestPath"
    Write-Host 'Remote builds using Dockerfile.remote targets api-offline/web-prebuilt and runtime verification remain required.'
}
finally {
    $env:PIP_CACHE_DIR = $savedPipCache
    $env:PIP_DISABLE_PIP_VERSION_CHECK = $savedPipVersionCheck
    Pop-Location
}
