#requires -Version 7.0
<#
Upload one immutable release to its pinned SSH host, then run server-start.sh.
No local Docker commands. The password file is never uploaded.
#>
[CmdletBinding()]
param(
    [Parameter(Mandatory)][string]$Server,
    [Parameter(Mandatory)][string]$PasswordFile,
    [Parameter(Mandatory)][string]$KnownHosts,
    [Parameter(Mandatory)][ValidatePattern('^[a-zA-Z0-9][a-zA-Z0-9._-]{0,127}$')][string]$Tag,
    [string]$ArchivePath,
    [string]$ProdEnvFile,
    [ValidateRange(1, 65535)][int]$Port = 22,
    [ValidateRange(30, 7200)][int]$TimeoutSeconds = 300
)
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot '../scripts/Enter-Dev.ps1')
Push-Location $FsmProjectRoot
try {
    if (!$ArchivePath) { $ArchivePath = Join-Path $FsmProjectRoot ".artifacts/fsm-$Tag.tar.gz" }
    if (!$ProdEnvFile) { $ProdEnvFile = Join-Path $FsmProjectRoot '.env.prod' }
    if (![System.IO.Path]::IsPathRooted($PasswordFile)) { throw 'PasswordFile must be an explicit absolute path.' }
    if (![System.IO.Path]::IsPathRooted($KnownHosts)) { $KnownHosts = Join-Path $FsmProjectRoot $KnownHosts }
    $arguments = @(
        'run', '--locked', '--with', 'paramiko==5.1.0', 'python',
        (Join-Path $PSScriptRoot 'ssh_transport.py'),
        '--server', $Server, '--password-file', $PasswordFile,
        '--known-hosts', $KnownHosts, '--tag', $Tag,
        '--archive', $ArchivePath, '--prod-env', $ProdEnvFile,
        '--port', [string]$Port, '--timeout', [string]$TimeoutSeconds
    )
    & uv @arguments
    if ($LASTEXITCODE -ne 0) { throw 'Release upload/start failed. Preserve remote evidence and inspect its state before retrying with a new tag.' }
}
finally { Pop-Location }
