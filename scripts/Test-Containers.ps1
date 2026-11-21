#requires -Version 7.0
<#
Run against local, prebuilt Linux images only. This starts/restarts project fsm,
confirms the traffic-light demo if pending, and saves one new acceptance trace.
It never removes containers or volumes. Use a dedicated local .env with
COOKIE_SECURE=false; production HTTPS acceptance is a separate deployment gate.
#>
param([string]$EnvFile = '.env', [switch]$PassThru)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Enter-Dev.ps1')
Push-Location $FsmProjectRoot
$savedDockerConfig = $env:DOCKER_CONFIG
$savedDockerContext = $env:DOCKER_CONTEXT
$savedDockerHost = $env:DOCKER_HOST
$script:DockerConnectionArguments = @()
$script:ComposeArguments = @()
$script:Stage = 'preflight'
$reportPath = $null
$report = [ordered]@{
    started_at = [DateTimeOffset]::UtcNow.ToString('o')
    status = 'running'
    scope = 'Local Docker resources, same-origin HTTP, deterministic API and persistence'
    project = 'fsm'
    llm_verified = $false
    browser_verified = $false
    checks = @()
}

function Assert-Condition([bool]$Condition, [string]$Message) {
    if (!$Condition) { throw $Message }
}

function Invoke-FsmDocker([string[]]$Arguments) {
    # Capture stdout/stderr: config and inspect can contain credentials. Never
    # echo arbitrary Docker output or include it in exceptions/reports.
    $output = @(& $script:DockerPath @script:DockerConnectionArguments @Arguments 2>&1)
    if ($LASTEXITCODE -ne 0) { throw "Docker failed during $script:Stage (exit $LASTEXITCODE)." }
    return ($output -join "`n")
}

function Invoke-FsmCompose([string[]]$Arguments) {
    return Invoke-FsmDocker ($script:ComposeArguments + $Arguments)
}

function ConvertFrom-DockerJson([string]$Text) {
    try { return ConvertFrom-Json -InputObject $Text -Depth 60 }
    catch { throw "Docker returned unreadable JSON during $script:Stage." }
}

function Assert-WorkspaceDirectory([string]$Directory) {
    Assert-Condition ($Directory.StartsWith($FsmProjectRoot + [System.IO.Path]::DirectorySeparatorChar, [System.StringComparison]::OrdinalIgnoreCase)) 'Container tooling output resolves outside the project.'
    $item = Get-Item -LiteralPath $Directory
    while ($item.FullName -ne $FsmProjectRoot) {
        Assert-Condition (!($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint)) 'Container tooling output may not traverse directory links.'
        $item = $item.Parent
    }
}

function Add-Check([string]$Name) {
    $report.checks += $Name
    Write-Host "PASS: $Name"
}

function Invoke-FsmHttp([string]$Path, [string]$Method = 'GET', $Body = $null) {
    $parameters = @{
        Uri = "$script:BaseUrl$Path"; Method = $Method
        WebSession = $script:HttpSession; TimeoutSec = 15; NoProxy = $true
        Headers = @{ Origin = $script:BaseUrl }
    }
    if ($Method -ne 'GET') {
        $parameters.ContentType = 'application/json'
        $parameters.Body = ConvertTo-Json -InputObject $Body -Depth 30 -Compress
    }
    try { return Invoke-RestMethod @parameters }
    catch { throw "HTTP acceptance failed during $script:Stage ($Method $Path)." }
}

function Read-Container([string]$Service) {
    $identifier = (Invoke-FsmCompose @('ps', '--quiet', $Service)).Trim()
    Assert-Condition ($identifier -match '^[a-f0-9]{12,64}$') "Expected one running $Service container."
    $containers = @(ConvertFrom-DockerJson (Invoke-FsmDocker @('inspect', $identifier)))
    Assert-Condition ($containers.Count -eq 1) "Expected one $Service inspect result."
    return $containers[0]
}

function Wait-Healthy {
    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    do {
        $api = Read-Container 'api'
        $web = Read-Container 'web'
        if ($api.State.Health.Status -eq 'healthy' -and $web.State.Health.Status -eq 'healthy') { return }
        Assert-Condition ($api.State.Running -and $web.State.Running) 'A container stopped during readiness.'
        if ([DateTime]::UtcNow -ge $deadline) { throw 'Containers did not become healthy within 90 seconds.' }
        Start-Sleep -Milliseconds 500
    } while ($true)
}

function Assert-TraceEqual($Expected, $Actual) {
    foreach ($name in @('trace_id', 'model_version_id', 'version', 'current_state')) {
        Assert-Condition ($Expected.$name -ceq $Actual.$name) "Persisted trace differs at $name."
    }
    $expectedLogs = @($Expected.trace_logs)
    $actualLogs = @($Actual.trace_logs)
    Assert-Condition ($expectedLogs.Count -eq $actualLogs.Count) 'Persisted trace length differs.'
    for ($index = 0; $index -lt $expectedLogs.Count; $index++) {
        foreach ($name in @('node_id', 'step', 'source', 'event', 'target', 'status')) {
            Assert-Condition ($expectedLogs[$index].$name -ceq $actualLogs[$index].$name) "Persisted trace step $index differs at $name."
        }
    }
}

try {
    $script:DockerPath = (Get-Command docker -CommandType Application -ErrorAction Stop).Source
    # Resolve the user's selected endpoint before switching CLI caches to the
    # workspace. Explicit --host then prevents accidental remote context use.
    if ($env:DOCKER_CONTEXT) {
        $endpoint = (Invoke-FsmDocker @('context', 'inspect', $env:DOCKER_CONTEXT, '--format', '{{.Endpoints.docker.Host}}')).Trim()
    } elseif ($env:DOCKER_HOST) {
        $endpoint = $env:DOCKER_HOST
    } else {
        $contextName = (Invoke-FsmDocker @('context', 'show')).Trim()
        $endpoint = (Invoke-FsmDocker @('context', 'inspect', $contextName, '--format', '{{.Endpoints.docker.Host}}')).Trim()
    }
    Assert-Condition ($endpoint -match '^(npipe:////\./pipe/[^\r\n]+|unix:///[^\r\n]+)$') 'Only a local named-pipe or Unix-socket Docker endpoint is allowed.'
    $dockerDirectory = Join-Path $FsmProjectRoot '.cache/docker'
    New-Item -ItemType Directory -Force $dockerDirectory | Out-Null
    $dockerDirectory = (Resolve-Path -LiteralPath $dockerDirectory).Path
    Assert-WorkspaceDirectory $dockerDirectory
    $env:DOCKER_CONFIG = $dockerDirectory
    $env:DOCKER_CONTEXT = $null
    $env:DOCKER_HOST = $null
    $script:DockerConnectionArguments = @('--host', $endpoint)
    Assert-Condition ((Invoke-FsmDocker @('info', '--format', '{{.OSType}}')).Trim() -eq 'linux') 'Docker must be running Linux containers.'
    $composeVersion = (Invoke-FsmDocker @('compose', 'version', '--short')).Trim()
    $buildxVersion = (Invoke-FsmDocker @('buildx', 'version')).Trim()
    $environmentPath = if ([System.IO.Path]::IsPathRooted($EnvFile)) { $EnvFile } else { Join-Path $FsmProjectRoot $EnvFile }
    $environmentPath = (Resolve-Path -LiteralPath $environmentPath).Path
    Assert-Condition (Test-Path -LiteralPath $environmentPath -PathType Leaf) 'EnvFile must be an existing file.'
    $script:ComposeArguments = @('compose', '-p', 'fsm', '--env-file', $environmentPath, '-f', (Join-Path $FsmProjectRoot 'docker-compose.yml'))
    [void](Invoke-FsmCompose @('config', '--quiet'))
    $configuration = ConvertFrom-DockerJson (Invoke-FsmCompose @('config', '--format', 'json'))
    Assert-Condition ($configuration.name -eq 'fsm') 'Compose project must be fsm.'
    Assert-Condition ($configuration.services.api.environment.COOKIE_SECURE -eq 'false') 'Use a local EnvFile with COOKIE_SECURE=false for this HTTP acceptance script.'
    Assert-Condition ($configuration.services.api.environment.DATABASE_PATH -eq '/data/fsm.sqlite3') 'Container database path must be /data/fsm.sqlite3.'
    $password = [string]$configuration.services.api.environment.SHARED_PASSWORD
    Assert-Condition ($password.Length -ge 8) 'A valid shared password is required in EnvFile.'
    Assert-Condition (!$configuration.services.api.build -and !$configuration.services.web.build) 'Compose must reference prebuilt images only.'
    $webPorts = @($configuration.services.web.ports | Where-Object { $_.target -eq 8080 })
    Assert-Condition ($webPorts.Count -eq 1) 'Expected one Web mapping for container port 8080.'
    Assert-Condition ([string]$webPorts[0].published -match '^\d+$') 'Web published port must be one numeric port.'
    $httpPort = [int]$webPorts[0].published
    Assert-Condition ($httpPort -gt 0 -and $httpPort -le 65535) 'Invalid Web port.'
    $bindAddress = [string]$webPorts[0].host_ip
    Assert-Condition ($bindAddress -in @('', '0.0.0.0', '127.0.0.1', '::', '::1')) 'Local acceptance requires a loopback or wildcard Web bind address.'
    $script:BaseUrl = if ($bindAddress -in @('::', '::1')) { "http://[::1]:$httpPort" } else { "http://127.0.0.1:$httpPort" }
    $runId = [DateTime]::UtcNow.ToString('yyyyMMdd-HHmmss') + '-' + [Guid]::NewGuid().ToString('N').Substring(0, 8)
    $artifactDirectory = Join-Path $FsmProjectRoot ".artifacts/containers/$runId"
    New-Item -ItemType Directory -Force $artifactDirectory | Out-Null
    $artifactDirectory = (Resolve-Path -LiteralPath $artifactDirectory).Path
    Assert-WorkspaceDirectory $artifactDirectory
    $reportPath = Join-Path $artifactDirectory 'acceptance.json'
    $report.compose_version = $composeVersion
    $report.buildx_version = $buildxVersion
    $report.base_url = $script:BaseUrl

    $script:Stage = 'start local fsm containers'
    Write-Host 'Starting local project fsm; this run will confirm the traffic-light demo and create a trace.'
    [void](Invoke-FsmCompose @('up', '-d', '--no-build', '--wait', '--wait-timeout', '90'))
    Wait-Healthy
    Add-Check 'Both prebuilt containers are healthy'
    $script:Stage = 'inspect resource and persistence configuration'
    $api = Read-Container 'api'
    $web = Read-Container 'web'
    foreach ($entry in @(@{ Name = 'api'; Value = $api; Memory = 640MB; Cpu = 1500000000 }, @{ Name = 'web'; Value = $web; Memory = 128MB; Cpu = 500000000 })) {
        $item = $entry.Value
        Assert-Condition ($item.HostConfig.Memory -eq $entry.Memory) "$($entry.Name) memory limit differs from the 2C2G plan."
        Assert-Condition ($item.HostConfig.NanoCpus -eq $entry.Cpu) "$($entry.Name) CPU limit differs from the 2C2G plan."
        Assert-Condition ($item.Config.User -eq '10001:10001') "$($entry.Name) must run as the designated non-root user."
        Assert-Condition ([bool]$item.HostConfig.ReadonlyRootfs) "$($entry.Name) root filesystem must be read-only."
        Assert-Condition ($item.Config.Labels.'com.docker.compose.project' -eq 'fsm') 'Unexpected Compose project label.'
        Assert-Condition ($item.HostConfig.LogConfig.Type -eq 'json-file' -and $item.HostConfig.LogConfig.Config.'max-size' -eq '10m' -and $item.HostConfig.LogConfig.Config.'max-file' -eq '3') 'Container log rotation differs from the plan.'
    }
    $apiBindings = @($api.HostConfig.PortBindings.PSObject.Properties | Where-Object { $null -ne $_.Value -and @($_.Value).Count -gt 0 })
    Assert-Condition ($apiBindings.Count -eq 0) 'API must not publish any host ports.'
    $mount = @($api.Mounts | Where-Object { $_.Destination -eq '/data' })
    Assert-Condition ($mount.Count -eq 1 -and $mount[0].Type -eq 'volume' -and $mount[0].Name -eq 'fsm_data' -and $mount[0].RW) 'SQLite must use the writable fixed fsm_data volume.'
    $apiCommand = @($api.Config.Cmd)
    $workersIndex = [Array]::IndexOf($apiCommand, '--workers')
    Assert-Condition ($workersIndex -ge 0 -and $apiCommand[$workersIndex + 1] -eq '1' -and '--reload' -notin $apiCommand) 'API must use one Uvicorn worker without reload.'
    $report.resources = @(
        @{ service = 'api'; memory_bytes = $api.HostConfig.Memory; nano_cpus = $api.HostConfig.NanoCpus; user = $api.Config.User; image_id = $api.Image },
        @{ service = 'web'; memory_bytes = $web.HostConfig.Memory; nano_cpus = $web.HostConfig.NanoCpus; user = $web.Config.User; image_id = $web.Image }
    )
    Add-Check 'Actual memory/CPU/non-root/read-only/log limits and fixed SQLite volume match the plan'

    $script:Stage = 'same-origin HTTP and static assets'
    $script:HttpSession = [Microsoft.PowerShell.Commands.WebRequestSession]::new()
    $health = Invoke-FsmHttp '/api/health'
    Assert-Condition ($health.status -eq 'ok' -and $health.service -eq 'fsm-api') 'Proxy health response is invalid.'
    $html = Invoke-WebRequest "$script:BaseUrl/" -TimeoutSec 15 -NoProxy
    Assert-Condition ($html.StatusCode -eq 200 -and $html.Content -match '<div id="root"></div>') 'Web did not serve the production app.'
    $assetPaths = @([regex]::Matches($html.Content, '(?:src|href)="(/assets/[^"<>]+\.(?:js|css))"') | ForEach-Object { $_.Groups[1].Value } | Select-Object -Unique)
    Assert-Condition ($assetPaths.Count -ge 2) 'Production HTML must reference compiled JavaScript and CSS.'
    foreach ($assetPath in $assetPaths) {
        $asset = Invoke-WebRequest "$script:BaseUrl$assetPath" -TimeoutSec 15 -NoProxy
        Assert-Condition ($asset.StatusCode -eq 200 -and $asset.RawContentLength -gt 0) 'A production asset could not be loaded.'
        Assert-Condition ($asset.Headers.'Content-Type' -notmatch 'text/html') 'Asset requests incorrectly returned SPA fallback HTML.'
    }
    Add-Check 'Nginx serves compiled assets and same-origin API health'

    $script:Stage = 'cookie login and classic models'
    $login = Invoke-FsmHttp '/api/auth/login' 'POST' @{ password = $password }
    Assert-Condition ($login.authenticated -eq $true) 'Login failed.'
    $cookie = @($script:HttpSession.Cookies.GetCookies([Uri]"$script:BaseUrl/api/") | Where-Object Name -EQ 'fsm_session')
    Assert-Condition ($cookie.Count -eq 1 -and $cookie[0].HttpOnly -and !$cookie[0].Secure -and $cookie[0].Path -eq '/api') 'HTTP session cookie flags differ from the local configuration.'
    Assert-Condition ((Invoke-FsmHttp '/api/auth/me').authenticated -eq $true) 'The session cookie is not usable.'
    $allModels = @()
    $offset = 0
    do {
        $page = Invoke-FsmHttp "/api/fsm/models?limit=100&offset=$offset"
        $allModels += @($page.items)
        $offset += @($page.items).Count
        Assert-Condition ($offset -ge $page.total -or @($page.items).Count -gt 0) 'Model pagination stopped before reaching the total.'
    } while ($offset -lt $page.total)
    foreach ($seed in @('login_lock', 'smart_door', 'traffic_light')) {
        Assert-Condition (@($allModels | Where-Object seed_key -EQ $seed).Count -eq 1) "Expected exactly one $seed classic example."
    }
    $traffic = @($allModels | Where-Object seed_key -EQ 'traffic_light')[0]
    $model = Invoke-FsmHttp "/api/fsm/models/$($traffic.id)?version_limit=100"
    $version = @($model.versions | Where-Object id -EQ $model.latest_version_id)[0]
    Assert-Condition ($null -ne $version -and $version.document.initial_state -eq 'red') 'The traffic-light demo was modified; acceptance will not rewrite it.'
    foreach ($edge in @(@{ source = 'red'; target = 'green' }, @{ source = 'green'; target = 'yellow' })) {
        Assert-Condition (@($version.document.transitions | Where-Object { $_.source -eq $edge.source -and $_.event -eq 'timer_tick' -and $_.target -eq $edge.target }).Count -eq 1) 'The traffic-light rules were modified; use a dedicated acceptance volume.'
    }
    $invalidEvent = 'container_unknown_' + [Guid]::NewGuid().ToString('N')
    Assert-Condition ($invalidEvent -notin @($version.document.events.id)) 'Unexpected event ID collision.'
    if ($version.status -eq 'pending') {
        $model = Invoke-FsmHttp "/api/fsm/models/$($traffic.id)/confirm" 'POST' @{ model_version_id = $version.id; accept_defaults = $true }
        $version = @($model.versions | Where-Object id -EQ $model.latest_version_id)[0]
    }
    Assert-Condition ($version.status -eq 'confirmed') 'The traffic-light version is not confirmed.'
    Add-Check 'HTTP cookie authenticates and all three classic examples exist'

    $script:Stage = 'deterministic simulation, invalid event and Undo'
    $trace = Invoke-FsmHttp '/api/simulations' 'POST' @{ model_version_id = $version.id }
    Assert-Condition ($trace.current_state -eq 'red' -and $trace.version -eq 0 -and @($trace.trace_logs).Count -eq 0) 'New simulation did not start at red.'
    $tracePath = "/api/simulations/$($trace.trace_id)"
    $trace = Invoke-FsmHttp "$tracePath/steps" 'POST' @{ event_id = 'timer_tick'; expected_version = $trace.version }
    Assert-Condition ($trace.current_state -eq 'green' -and $trace.version -eq 1) 'First timer event did not reach green.'
    $trace = Invoke-FsmHttp "$tracePath/steps" 'POST' @{ event_id = $invalidEvent; expected_version = $trace.version }
    $rejected = @($trace.trace_logs)[-1]
    Assert-Condition ($trace.current_state -eq 'green' -and $rejected.status -eq 'REJECTED' -and $rejected.source -eq $rejected.target -and $rejected.event -eq $invalidEvent) 'Unknown event did not preserve the state and record REJECTED.'
    $abandonedNode = $rejected.node_id
    $trace = Invoke-FsmHttp "$tracePath/undo" 'POST' @{ expected_version = $trace.version }
    Assert-Condition ($trace.current_state -eq 'green' -and @($trace.trace_logs).Count -eq 1 -and $trace.version -eq 3) 'Undo did not remove the rejected attempt.'
    $trace = Invoke-FsmHttp "$tracePath/steps" 'POST' @{ event_id = 'timer_tick'; expected_version = $trace.version }
    Assert-Condition ($trace.current_state -eq 'yellow' -and $trace.version -eq 4 -and @($trace.trace_logs).Count -eq 2 -and $abandonedNode -notin @($trace.trace_logs.node_id)) 'New branch did not reach yellow with only the effective path.'
    Assert-TraceEqual $trace (Invoke-FsmHttp "/api/traces/$($trace.trace_id)")
    $report.model_id = $model.id
    $report.model_version_id = $version.id
    $report.trace_id = $trace.trace_id
    $report.trace_version = $trace.version
    Add-Check 'Confirmed model, forward, REJECTED, Undo and new branch match the backend trace'

    $script:Stage = 'restart and persistence'
    [void](Invoke-FsmCompose @('restart', 'api', 'web'))
    Wait-Healthy
    Assert-Condition ((Invoke-FsmHttp '/api/auth/me').authenticated -eq $true) 'Existing session did not survive restart.'
    Assert-TraceEqual $trace (Invoke-FsmHttp "/api/traces/$($trace.trace_id)")
    $persistedModel = Invoke-FsmHttp "/api/fsm/models/$($model.id)?version_limit=100"
    Assert-Condition ($persistedModel.latest_version_id -eq $model.latest_version_id) 'Model version changed across restart.'
    [void](Invoke-FsmHttp '/api/auth/login' 'POST' @{ password = $password })
    Assert-TraceEqual $trace (Invoke-FsmHttp "/api/traces/$($trace.trace_id)")
    [void](Invoke-FsmHttp '/api/auth/logout' 'POST' @{})
    Add-Check 'Model, session and exact trace persist after restarting both containers and logging in again'

    $script:Stage = 'resource evidence'
    $api = Read-Container 'api'
    $web = Read-Container 'web'
    $statsText = Invoke-FsmDocker @('stats', '--no-stream', '--format', '{{json .}}', $api.Id, $web.Id)
    $stats = @($statsText -split "`r?`n" | Where-Object { $_.Trim() } | ForEach-Object { ConvertFrom-Json -InputObject $_ })
    Assert-Condition ($stats.Count -eq 2) 'Expected resource statistics for both containers.'
    $report.stats = @($stats | ForEach-Object { @{ name = $_.Name; cpu = $_.CPUPerc; memory = $_.MemUsage; memory_percent = $_.MemPerc; pids = $_.PIDs } })
    $report.stats | Format-Table | Out-Host
    $report.status = 'passed'
    Write-Host "Container acceptance passed. Evidence: $reportPath"
    Write-Host 'Services remain running. Browser/real LLM/public HTTPS acceptance must still be recorded separately.'
} catch {
    $report.status = 'failed'
    $report.failed_stage = $script:Stage
    # Deliberately exclude raw error text, HTTP responses and Docker inspect/config.
    Write-Warning "Container acceptance failed during $script:Stage; existing data and services were retained."
    throw
} finally {
    $password = $null
    $configuration = $null
    $env:DOCKER_CONFIG = $savedDockerConfig
    $env:DOCKER_CONTEXT = $savedDockerContext
    $env:DOCKER_HOST = $savedDockerHost
    try {
        if ($reportPath) {
            $report.finished_at = [DateTimeOffset]::UtcNow.ToString('o')
            [System.IO.File]::WriteAllText($reportPath, ($report | ConvertTo-Json -Depth 20), [System.Text.UTF8Encoding]::new($false))
        }
    } finally { Pop-Location }
}
if ($PassThru -and $report.status -eq 'passed') {
    [pscustomobject]@{ status = 'passed'; report_path = $reportPath }
}
