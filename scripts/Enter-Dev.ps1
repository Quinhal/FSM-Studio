# Dot-source from PowerShell 7: . ./scripts/Enter-Dev.ps1
#requires -Version 7.0
$FsmProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot '..'))
$FsmWorkspaceRoot = Split-Path -Parent $FsmProjectRoot

$env:UV_CACHE_DIR = Join-Path $FsmWorkspaceRoot '.cache/uv'
$env:UV_PYTHON_INSTALL_DIR = Join-Path $FsmWorkspaceRoot '.cache/uv-python'
$env:UV_PROJECT_ENVIRONMENT = Join-Path $FsmProjectRoot '.venv'
$env:UV_TOOL_DIR = Join-Path $FsmProjectRoot '.cache/uv-tools'
$env:UV_TOOL_BIN_DIR = Join-Path $FsmProjectRoot '.cache/uv-tools/bin'
$env:TEMP = Join-Path $FsmProjectRoot '.tmp'
$env:TMP = $env:TEMP
$env:TMPDIR = $env:TEMP
$env:PYTHONUTF8 = '1'
$env:PYTHONIOENCODING = 'utf-8'
$env:PYTHONLEGACYWINDOWSSTDIO = '0'
$env:PYTHONFAULTHANDLER = '1'
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::InputEncoding = [System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding = [System.Text.UTF8Encoding]::new($false)
$env:npm_config_cache = Join-Path $FsmProjectRoot '.cache/npm'
$env:npm_config_script_shell = (Get-Command pwsh -ErrorAction Stop).Source
$env:PYTHONPYCACHEPREFIX = Join-Path $FsmProjectRoot '.cache/pycache'
$env:RUFF_CACHE_DIR = Join-Path $FsmProjectRoot '.cache/ruff'
$env:PLAYWRIGHT_BROWSERS_PATH = Join-Path $FsmProjectRoot '.cache/ms-playwright'

foreach ($FsmDirectory in @(
    $env:UV_CACHE_DIR, $env:UV_PYTHON_INSTALL_DIR, $env:UV_TOOL_DIR,
    $env:UV_TOOL_BIN_DIR, $env:TEMP, $env:npm_config_cache,
    $env:PYTHONPYCACHEPREFIX, $env:RUFF_CACHE_DIR,
    $env:PLAYWRIGHT_BROWSERS_PATH, (Join-Path $FsmProjectRoot '.artifacts'),
    (Join-Path $FsmProjectRoot '.cache/pytest')
)) {
    New-Item -ItemType Directory -Path $FsmDirectory -Force | Out-Null
}
