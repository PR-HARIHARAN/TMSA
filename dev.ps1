<#
.SYNOPSIS
    Starts both the Talent Market Scout FastAPI backend and Vite frontend in one command.
.EXAMPLE
    .\dev.ps1
    .\dev.ps1 -AgentMode live
    .\dev.ps1 -BackendPort 8000 -FrontendPort 5173
#>
[CmdletBinding()]
param(
    [ValidateSet("simulated", "live")]
    [string]$AgentMode = "live",
    [int]$BackendPort = 8000,
    [int]$FrontendPort = 5173,
    [switch]$Reload
)

$ErrorActionPreference = "Stop"
$RepoRoot = $PSScriptRoot
$BackendDir = Join-Path $RepoRoot "backend"
$FrontendDir = Join-Path $RepoRoot "frontend"

function Stop-ProcessTree {
    param([System.Diagnostics.Process]$Process)
    if ($null -eq $Process) { return }
    try {
        if (-not $Process.HasExited) {
            & taskkill /PID $Process.Id /T /F *> $null
        }
    } catch {
        # Best-effort cleanup
    }
}

if (-not (Get-Command uv -ErrorAction SilentlyContinue)) {
    throw "'uv' was not found on PATH. Install uv before running this script."
}
if (-not (Get-Command npm -ErrorAction SilentlyContinue)) {
    throw "'npm' was not found on PATH. Install Node.js / npm before running this script."
}

if (-not (Test-Path (Join-Path $BackendDir ".venv"))) {
    Write-Host "[setup] Syncing backend/.venv with uv..." -ForegroundColor Cyan
    Push-Location $BackendDir
    try {
        uv sync --locked
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
}

if (-not (Test-Path (Join-Path $FrontendDir "node_modules"))) {
    Write-Host "[setup] Installing frontend dependencies with npm..." -ForegroundColor Cyan
    Push-Location $FrontendDir
    try {
        npm install
        if ($LASTEXITCODE -ne 0) { exit $LASTEXITCODE }
    } finally {
        Pop-Location
    }
}

# Surface a friendly reminder if DATABASE_URL is missing in env and .env files
$hasDatabaseUrl = [bool]$env:DATABASE_URL
if (-not $hasDatabaseUrl) {
    foreach ($envFile in @((Join-Path $RepoRoot ".env"), (Join-Path $BackendDir ".env"))) {
        if (Test-Path $envFile) {
            $match = Select-String -Path $envFile -Pattern "^\s*DATABASE_URL\s*=\s*\S+" -Quiet
            if ($match) {
                $hasDatabaseUrl = $true
                break
            }
        }
    }
}
if (-not $hasDatabaseUrl) {
    Write-Warning "DATABASE_URL is not set in environment or .env; /readyz and DB-backed endpoints will return 503 until configured."
}

if ($AgentMode) {
    $env:AGENT_MODE = $AgentMode
}

$uvicornArgs = @(
    "run", "uvicorn", "talent_scout.api.main:create_app",
    "--factory",
    "--host", "127.0.0.1",
    "--port", "$BackendPort",
    "--loop", "asyncio:SelectorEventLoop",
    "--timeout-keep-alive", "75"
)
if ($Reload) {
    $uvicornArgs += "--reload"
}

$npmArgs = @("run", "dev", "--", "--port", "$FrontendPort")

Write-Host "============================================================" -ForegroundColor DarkGray
Write-Host "  Backend  (FastAPI):  http://127.0.0.1:$BackendPort" -ForegroundColor Green
Write-Host "  Frontend (Vite):     http://localhost:$FrontendPort" -ForegroundColor Green
Write-Host "  Press Ctrl+C to stop both services." -ForegroundColor DarkGray
Write-Host "============================================================" -ForegroundColor DarkGray

$backendProc = $null
$frontendProc = $null

try {
    $backendProc = Start-Process -FilePath "uv" -ArgumentList $uvicornArgs -WorkingDirectory $BackendDir -NoNewWindow -PassThru
    $frontendProc = Start-Process -FilePath "npm.cmd" -ArgumentList $npmArgs -WorkingDirectory $FrontendDir -NoNewWindow -PassThru

    while (-not $backendProc.HasExited -and -not $frontendProc.HasExited) {
        Start-Sleep -Milliseconds 300
    }

    if ($backendProc.HasExited) {
        Write-Warning "Backend exited with code $($backendProc.ExitCode)."
    }
    if ($frontendProc.HasExited) {
        Write-Warning "Frontend exited with code $($frontendProc.ExitCode)."
    }
} finally {
    Write-Host "`nStopping backend and frontend..." -ForegroundColor Yellow
    Stop-ProcessTree -Process $frontendProc
    Stop-ProcessTree -Process $backendProc
}
