#requires -Version 7.0
<#
Build both Linux images on a local Docker engine, require container acceptance,
export/compress/load-verify them, then publish a local archive plus metadata.
This is packaging evidence; browser, real LLM and public deployment gates remain.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$')][string]$Tag,
    [ValidateSet('linux/amd64', 'linux/arm64')][string]$Platform = 'linux/amd64',
    [string]$EnvFile = '.env'
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Enter-Dev.ps1')
Push-Location $FsmProjectRoot
$savedEnvironment = @{}
foreach ($name in @('DOCKER_CONFIG', 'DOCKER_CONTEXT', 'DOCKER_HOST', 'BUILDX_BUILDER', 'BUILDX_CONFIG')) {
    $savedEnvironment[$name] = [Environment]::GetEnvironmentVariable($name, 'Process')
}
$script:ReleaseConnectionArguments = @()
$script:ReleaseStage = 'preflight'
$configuration = $null
$releaseLock = $null
$releaseLockPath = $null

function Assert-Release([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw $Message }
}

function Invoke-ReleaseDocker([string[]]$Arguments) {
    # Docker config/inspect may contain credentials. Do not stream raw output.
    $output = @(& $script:ReleaseDockerPath @script:ReleaseConnectionArguments @Arguments 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Docker failed during $script:ReleaseStage (exit $LASTEXITCODE)." }
    return ($output -join "`n")
}

function Read-ReleaseJson([string]$Text) {
    try { return ConvertFrom-Json -InputObject $Text -Depth 60 }
    catch { throw "Docker returned unreadable JSON during $script:ReleaseStage." }
}

function Assert-ReleasePath([string]$Directory) {
    $resolved = (Resolve-Path -LiteralPath $Directory).Path
    Assert-Release ($resolved.StartsWith($FsmProjectRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) 'Release outputs must stay inside the project.'
    $item = Get-Item -LiteralPath $resolved
    while ($item.FullName -ne $FsmProjectRoot) {
        Assert-Release (!($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) 'Release paths may not traverse directory links.'
        $item = $item.Parent
    }
    return $resolved
}

function Read-ReleaseImage([string]$ImageTag) {
    $images = @(Read-ReleaseJson (Invoke-ReleaseDocker @('image', 'inspect', $ImageTag)))
    Assert-Release ($images.Count -eq 1) 'Expected one image per release tag.'
    $image = $images[0]
    Assert-Release ($image.Os -eq 'linux' -and $image.Architecture -eq $Platform.Split('/')[1]) "Image platform differs from requested $Platform."
    Assert-Release ($ImageTag -cin @($image.RepoTags)) 'Expected image tag is missing.'
    Assert-Release ($image.Id -match '^sha256:[a-f0-9]{64}$') 'Image ID is invalid.'
    return [pscustomobject]@{
        tag = $ImageTag; image_id = $image.Id; os = $image.Os
        architecture = $image.Architecture; repo_digests = @($image.RepoDigests)
    }
}

try {
    $artifactRoot = Assert-ReleasePath (Join-Path $FsmProjectRoot '.artifacts')
    $tarPath = Join-Path $artifactRoot "fsm-$Tag.tar"
    $gzipPath = "$tarPath.gz"
    $metadataPath = Join-Path $artifactRoot "fsm-$Tag.release.json"
    foreach ($path in @($tarPath, $gzipPath, "$gzipPath.sha256", $metadataPath)) {
        Assert-Release (!(Test-Path -LiteralPath $path)) 'This release tag already has artifacts; choose a new tag.'
    }
    $script:ReleaseDockerPath = (Get-Command docker -CommandType Application -ErrorAction Stop).Source
    # Resolve user-selected context read-only, then force the chosen local endpoint.
    if ($env:DOCKER_CONTEXT) {
        $endpoint = (Invoke-ReleaseDocker @('context', 'inspect', $env:DOCKER_CONTEXT, '--format', '{{.Endpoints.docker.Host}}')).Trim()
    } elseif ($env:DOCKER_HOST) {
        $endpoint = $env:DOCKER_HOST
    } else {
        $contextName = (Invoke-ReleaseDocker @('context', 'show')).Trim()
        $endpoint = (Invoke-ReleaseDocker @('context', 'inspect', $contextName, '--format', '{{.Endpoints.docker.Host}}')).Trim()
    }
    Assert-Release ($endpoint -match '^(npipe:////\./pipe/[^\r\n]+|unix:///[^\r\n]+)$') 'Only a local named-pipe or Unix-socket Docker endpoint is allowed.'
    $dockerConfig = Join-Path $FsmProjectRoot '.cache/docker'
    $buildxConfig = Join-Path $FsmProjectRoot '.cache/docker/buildx'
    New-Item -ItemType Directory -Force $dockerConfig, $buildxConfig | Out-Null
    $env:DOCKER_CONFIG = Assert-ReleasePath $dockerConfig
    $env:BUILDX_CONFIG = Assert-ReleasePath $buildxConfig
    $env:DOCKER_CONTEXT = $null
    $env:DOCKER_HOST = $endpoint
    $env:BUILDX_BUILDER = $null
    $script:ReleaseConnectionArguments = @('--host', $endpoint)
    Assert-Release ((Invoke-ReleaseDocker @('info', '--format', '{{.OSType}}')).Trim() -eq 'linux') 'Docker must be running Linux containers.'
    [void](Invoke-ReleaseDocker @('buildx', 'version'))
    [void](Invoke-ReleaseDocker @('compose', 'version', '--short'))
    $environmentPath = if ([System.IO.Path]::IsPathRooted($EnvFile)) { $EnvFile } else { Join-Path $FsmProjectRoot $EnvFile }
    $environmentPath = (Resolve-Path -LiteralPath $environmentPath).Path
    Assert-Release (Test-Path -LiteralPath $environmentPath -PathType Leaf) 'EnvFile must be an existing local configuration file.'
    $compose = @('compose', '-p', 'fsm', '--env-file', $environmentPath, '-f', (Join-Path $FsmProjectRoot 'docker-compose.yml'))
    [void](Invoke-ReleaseDocker ($compose + @('config', '--quiet')))
    $configuration = Read-ReleaseJson (Invoke-ReleaseDocker ($compose + @('config', '--format', 'json')))
    $imageTags = @("fsm-api:$Tag", "fsm-web:$Tag")
    Assert-Release ($configuration.services.api.image -ceq $imageTags[0] -and $configuration.services.web.image -ceq $imageTags[1]) 'EnvFile image tags must exactly match fsm-api:<Tag> and fsm-web:<Tag>.'
    Assert-Release ($configuration.services.api.environment.COOKIE_SECURE -eq 'false') 'Packaging acceptance requires local HTTP configuration with COOKIE_SECURE=false.'
    Assert-Release (!$configuration.services.api.build -and !$configuration.services.web.build) 'Release Compose must use prebuilt images only.'
    $configuration = $null
    # Reserve this tag before building. Concurrent runs must not overwrite the
    # same export; a hard interruption leaves a visible lock for investigation.
    $releaseLockPath = Join-Path $artifactRoot "fsm-$Tag.release.lock"
    $releaseLock = [System.IO.File]::Open($releaseLockPath, [System.IO.FileMode]::CreateNew, [System.IO.FileAccess]::ReadWrite, [System.IO.FileShare]::None)
    foreach ($path in @($tarPath, $gzipPath, "$gzipPath.sha256", $metadataPath)) {
        Assert-Release (!(Test-Path -LiteralPath $path)) 'This tag acquired artifacts before reservation; choose a new tag.'
    }

    $script:ReleaseStage = 'build API image'
    Write-Host "Building API for $Platform (may take several minutes)."
    [void](Invoke-ReleaseDocker @('buildx', 'build', '--builder', 'default', '--platform', $Platform, '--target', 'api-runtime', '--tag', $imageTags[0], '--load', '.'))
    $script:ReleaseStage = 'build Web image'
    Write-Host "Building Web for $Platform (may take several minutes)."
    [void](Invoke-ReleaseDocker @('buildx', 'build', '--builder', 'default', '--platform', $Platform, '--target', 'web-runtime', '--tag', $imageTags[1], '--load', '.'))
    $beforeImages = @($imageTags | ForEach-Object { Read-ReleaseImage $_ })

    $script:ReleaseStage = 'container acceptance'
    $acceptance = & (Join-Path $PSScriptRoot 'Test-Containers.ps1') -EnvFile $environmentPath -PassThru
    Assert-Release ($acceptance.status -eq 'passed' -and $acceptance.report_path) 'Container acceptance did not return a successful report.'
    $acceptancePath = (Resolve-Path -LiteralPath $acceptance.report_path).Path
    [void](Assert-ReleasePath (Split-Path -Parent $acceptancePath))
    $accepted = Read-ReleaseJson ([System.IO.File]::ReadAllText($acceptancePath))
    Assert-Release ($accepted.status -eq 'passed') 'Container acceptance report is not successful.'
    foreach ($image in $beforeImages) {
        Assert-Release ($image.image_id -in @($accepted.resources.image_id)) 'Accepted containers do not use both newly built images.'
    }
    # Test-Containers runs in its own script scope and restores Docker variables;
    # retain an explicit endpoint for all following export/load operations.
    $script:ReleaseStage = 'export images'
    foreach ($image in $beforeImages) {
        $current = Read-ReleaseImage $image.tag
        Assert-Release ($current.image_id -ceq $image.image_id) 'A release tag changed after container acceptance; refusing export.'
    }
    [void](Invoke-ReleaseDocker (@('save', '--output', $tarPath) + $imageTags))
    Assert-Release ((Get-Item -LiteralPath $tarPath).Length -gt 0) 'Docker exported an empty archive.'
    $script:ReleaseStage = 'compress archive'
    $compressed = & (Join-Path $PSScriptRoot 'Compress-Release.ps1') -TarPath $tarPath -KeepSource
    Assert-Release ($compressed.archive_path -eq $gzipPath -and $compressed.sha256 -match '^[a-f0-9]{64}$') 'Archive compression did not produce its checksum.'

    $script:ReleaseStage = 'load and inspect compressed archive'
    [void](Invoke-ReleaseDocker @('load', '--input', $gzipPath))
    $afterImages = @($imageTags | ForEach-Object { Read-ReleaseImage $_ })
    for ($index = 0; $index -lt $beforeImages.Count; $index++) {
        Assert-Release ($afterImages[$index].image_id -ceq $beforeImages[$index].image_id) 'Loaded image ID differs from the tested image.'
    }
    Assert-Release ((Get-FileHash -LiteralPath $gzipPath -Algorithm SHA256).Hash.ToLowerInvariant() -ceq $compressed.sha256) 'Archive checksum changed after load verification.'
    $metadata = [ordered]@{
        release_tag = $Tag
        created_at = [DateTimeOffset]::UtcNow.ToString('o')
        platform = $Platform
        archive = [System.IO.Path]::GetFileName($gzipPath)
        sha256 = $compressed.sha256
        size_bytes = $compressed.size_bytes
        images = $afterImages
        container_acceptance = [System.IO.Path]::GetRelativePath($FsmProjectRoot, $acceptancePath).Replace('\', '/')
        container_verified = $true
        archive_load_verified = $true
        browser_verified = $false
        real_llm_verified = $false
        public_deployment_verified = $false
    }
    $metadataStream = $null
    try {
        $metadataStream = [System.IO.File]::Open($metadataPath, [System.IO.FileMode]::CreateNew)
        $bytes = [System.Text.UTF8Encoding]::new($false).GetBytes(($metadata | ConvertTo-Json -Depth 20))
        $metadataStream.Write($bytes)
    }
    finally { if ($metadataStream) { $metadataStream.Dispose() } }
    # Delete only after compression, checksum, load and image-ID checks succeed.
    $resolvedTar = Get-Item -LiteralPath $tarPath
    Assert-Release ($resolvedTar.DirectoryName -eq $artifactRoot -and $resolvedTar.Name -ceq "fsm-$Tag.tar" -and !($resolvedTar.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) 'Intermediate archive path changed; refusing cleanup.'
    Remove-Item -LiteralPath $resolvedTar.FullName
    Write-Host "Release archive verified: $gzipPath"
    Write-Host "SHA-256: $($compressed.sha256)"
    Write-Host "Metadata: $metadataPath"
    Write-Host 'Container packaging passed. Browser, real LLM and public deployment acceptance remain separate gates.'
} catch {
    Write-Warning "Release stopped during $script:ReleaseStage. Existing archives and intermediate files were retained; no production deployment was attempted."
    throw
} finally {
    $configuration = $null
    try {
        if ($releaseLock) {
            $releaseLock.Dispose()
            $checkedLock = Get-Item -LiteralPath $releaseLockPath
            Assert-Release ($checkedLock.DirectoryName -eq $artifactRoot -and $checkedLock.Name -ceq "fsm-$Tag.release.lock" -and !($checkedLock.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) 'Release lock path changed; refusing cleanup.'
            Remove-Item -LiteralPath $checkedLock.FullName
        }
    } finally {
        foreach ($name in $savedEnvironment.Keys) { [Environment]::SetEnvironmentVariable($name, $savedEnvironment[$name], 'Process') }
        Pop-Location
    }
}
