#requires -Version 7.0
$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'Enter-Dev.ps1')

Push-Location $FsmProjectRoot
try {
    uv sync --locked --group dev
    if ($LASTEXITCODE -ne 0) { throw 'uv sync failed' }
    uv run --locked ruff check backend
    if ($LASTEXITCODE -ne 0) { throw 'Python lint failed' }
    uv run --locked ruff format --check backend
    if ($LASTEXITCODE -ne 0) { throw 'Python format check failed' }
    uv run --locked pytest -q
    if ($LASTEXITCODE -ne 0) { throw 'Backend tests failed' }
    npm --prefix frontend run typecheck
    if ($LASTEXITCODE -ne 0) { throw 'TypeScript check failed' }
    npm --prefix frontend run test -- --run
    if ($LASTEXITCODE -ne 0) { throw 'Frontend tests failed' }
    npm --prefix frontend run build
    if ($LASTEXITCODE -ne 0) { throw 'Frontend build failed' }
}
finally {
    Pop-Location
}
