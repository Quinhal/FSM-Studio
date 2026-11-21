#requires -Version 7.0
<#
Compress an exported .artifacts/*.tar with native .NET streams. No gzip CLI.
KeepSource lets Build-Release wait for docker-load verification before deleting
the tar. Every failure retains the source and any partial output for diagnosis.
#>
[CmdletBinding()]
param(
    [string]$TarPath,
    [switch]$KeepSource
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Enter-Dev.ps1')

function Assert-ReleaseDirectory([string]$Directory, [string]$Boundary) {
    $resolved = (Resolve-Path -LiteralPath $Directory).Path
    $root = (Resolve-Path -LiteralPath $Boundary).Path
    if ($resolved -ne $root -and !$resolved.StartsWith($root + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw 'Archive output resolves outside its intended workspace directory.'
    }
    $item = Get-Item -LiteralPath $resolved
    while ($item.FullName -ne $FsmProjectRoot) {
        if ($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) { throw 'Archive output may not traverse directory links.' }
        $item = $item.Parent
        if (!$item) { throw 'Archive output is not inside the project.' }
    }
    return $resolved
}

function Compress-FsmArchive([string]$SourcePath, [string]$Boundary, [bool]$RetainSource) {
    $source = Get-Item -LiteralPath $SourcePath -ErrorAction Stop
    if ($source.PSIsContainer -or $source.Extension -cne '.tar' -or ($source.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
        throw 'Source must be an ordinary .tar file.'
    }
    $directory = Assert-ReleaseDirectory $source.DirectoryName $Boundary
    $resolvedTar = $source.FullName
    $gzipPath = "$resolvedTar.gz"
    $checksumPath = "$gzipPath.sha256"
    if ((Test-Path -LiteralPath $gzipPath) -or (Test-Path -LiteralPath $checksumPath)) {
        throw 'Compressed archive/checksum already exists; choose a new release tag.'
    }
    $sourceStream = $targetStream = $gzipStream = $null
    try {
        $sourceStream = [System.IO.File]::OpenRead($resolvedTar)
        $targetStream = [System.IO.File]::Open($gzipPath, [System.IO.FileMode]::CreateNew)
        $gzipStream = [System.IO.Compression.GZipStream]::new(
            $targetStream, [System.IO.Compression.CompressionLevel]::Optimal, $true)
        $sourceStream.CopyTo($gzipStream)
    }
    finally {
        try { if ($null -ne $gzipStream) { $gzipStream.Dispose() } }
        finally {
            try { if ($null -ne $targetStream) { $targetStream.Dispose() } }
            finally { if ($null -ne $sourceStream) { $sourceStream.Dispose() } }
        }
    }
    # Reached only after successful compression and complete stream disposal.
    $hash = (Get-FileHash -LiteralPath $gzipPath -Algorithm SHA256).Hash.ToLowerInvariant()
    $checksumStream = $null
    try {
        $checksumStream = [System.IO.File]::Open($checksumPath, [System.IO.FileMode]::CreateNew)
        $bytes = [System.Text.UTF8Encoding]::new($false).GetBytes("$hash  $([System.IO.Path]::GetFileName($gzipPath))`n")
        $checksumStream.Write($bytes)
    }
    finally { if ($checksumStream) { $checksumStream.Dispose() } }
    if (!$RetainSource) {
        $checked = Get-Item -LiteralPath $resolvedTar
        if ($checked.DirectoryName -ne $directory -or $checked.FullName -ne $resolvedTar -or ($checked.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) {
            throw 'Intermediate tar path changed; refusing cleanup.'
        }
        Remove-Item -LiteralPath $resolvedTar
    }
    return [pscustomobject]@{
        archive_path = $gzipPath
        checksum_path = $checksumPath
        sha256 = $hash
        size_bytes = (Get-Item -LiteralPath $gzipPath).Length
        source_retained = $RetainSource
    }
}

# Dot-sourcing exposes the small helper to the focused archive self-check.
if ($MyInvocation.InvocationName -eq '.') { return }
if (!$TarPath) { throw 'TarPath is required.' }
$path = if ([System.IO.Path]::IsPathRooted($TarPath)) { $TarPath } else { Join-Path $FsmProjectRoot $TarPath }
Compress-FsmArchive $path (Join-Path $FsmProjectRoot '.artifacts') ([bool]$KeepSource)
