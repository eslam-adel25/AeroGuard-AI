$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path $PSScriptRoot).Path
$backendDir = Join-Path $repoRoot "backend"
$frontendDir = Join-Path $repoRoot "frontend"
$desktopLauncher = Join-Path $repoRoot "run-desktop-dev.ps1"
$logsDir = Join-Path $repoRoot "logs"
$assertionKeyDir = Join-Path $env:LOCALAPPDATA "AeroGuard-Dev\LegacyCentralAssertion"
$legacyPrivateKeyPath = Join-Path $assertionKeyDir "legacy-assertion-private.pem"
$centralPublicKeyPath = Join-Path $assertionKeyDir "central-assertion-public.pem"
$assertionKid = "aeroguard-dev-ev12-01"

if (-not (Test-Path $desktopLauncher -PathType Leaf)) {
    throw "Missing run-desktop-dev.ps1 at $desktopLauncher"
}
if (-not (Test-Path $legacyPrivateKeyPath -PathType Leaf)) {
    throw "Missing the protected Legacy assertion private key at $legacyPrivateKeyPath"
}
if (-not (Test-Path $centralPublicKeyPath -PathType Leaf)) {
    throw "Missing the Central assertion public key at $centralPublicKeyPath"
}

$pythonPath = Join-Path $backendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonPath -PathType Leaf)) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        throw "Python was not found. Create or activate the backend virtual environment before starting AeroGuard development."
    }
    $pythonPath = $pythonCommand.Source
}

if ([string]::IsNullOrWhiteSpace($env:AEROGUARD_CENTRAL_DATABASE_URL)) {
    throw "AEROGUARD_CENTRAL_DATABASE_URL must be securely injected into the process and target aeroguard_central_test."
}
& $pythonPath -c "import os,sys; from urllib.parse import urlsplit; u=urlsplit(os.environ.get('AEROGUARD_CENTRAL_DATABASE_URL','')); sys.exit(0 if u.scheme.lower().split('+')[0] in ('postgres','postgresql') and u.hostname and u.path.lstrip('/') == 'aeroguard_central_test' else 1)" 2>$null
if ($LASTEXITCODE -ne 0) {
    throw "AEROGUARD_CENTRAL_DATABASE_URL must target the existing aeroguard_central_test PostgreSQL database."
}

function Assert-PortAvailable([int]$Port) {
    $listeners = Get-NetTCPConnection -State Listen -LocalPort $Port -ErrorAction SilentlyContinue
    if ($listeners) {
        throw "Required port $Port is already in use. No existing process was stopped."
    }
}

foreach ($port in @(8000, 8001, 8002, 5174, 5175)) {
    Assert-PortAvailable $port
}

New-Item -ItemType Directory -Force -Path $logsDir | Out-Null

function Wait-ForHttp(
    [string]$Url,
    [int]$TimeoutSeconds = 60,
    [string]$Description = "endpoint",
    [string]$ExpectedRuntimeProfile = "",
    [string]$ExpectedDatabaseName = ""
) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $lastError = $null
    while ((Get-Date) -lt $deadline) {
        try {
            $response = Invoke-WebRequest -Uri $Url -UseBasicParsing -Method Get -TimeoutSec 10
        } catch {
            $lastError = $_.Exception.Message
            Start-Sleep -Seconds 2
            continue
        }
        if ($response.StatusCode -ge 200 -and $response.StatusCode -lt 400) {
            if ($ExpectedRuntimeProfile) {
                try {
                    $readiness = $response.Content | ConvertFrom-Json -ErrorAction Stop
                } catch {
                    $lastError = "Readiness response was not valid JSON."
                    Start-Sleep -Seconds 2
                    continue
                }
                if (
                    $readiness.runtime_profile -ne $ExpectedRuntimeProfile -or
                    $readiness.database_name -ne $ExpectedDatabaseName -or
                    $readiness.api_routes_ready -ne $true
                ) {
                    throw "$Description did not report the expected runtime, database, and API routes."
                }
            }
            return
        }
        Start-Sleep -Seconds 2
    }
    throw "Timed out waiting for $Description at $Url. $lastError"
}

$centralProcess = $null
$legacyProcess = $null
$frontendProcess = $null
try {
    Write-Host "Starting Central backend on http://127.0.0.1:8000..."
    $centralProcess = Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-Command",
        "& { `$env:ENVIRONMENT='development'; `$env:AEROGUARD_RUNTIME_PROFILE='central'; `$env:AEROGUARD_DEV_CENTRAL_ORIGIN='http://127.0.0.1:8000'; `$env:AEROGUARD_CENTRAL_ASSERTION_PUBLIC_KEY_PATH='$centralPublicKeyPath'; `$env:AEROGUARD_CENTRAL_ASSERTION_KID='$assertionKid'; Remove-Item Env:AEROGUARD_LOCAL_DATABASE_URL -ErrorAction SilentlyContinue; Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_LEGACY_ASSERTION_PRIVATE_KEY_PATH -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_LEGACY_ASSERTION_KID -ErrorAction SilentlyContinue; & '$pythonPath' -m uvicorn app.main:app --host 127.0.0.1 --port 8000 }"
    ) -WorkingDirectory $backendDir -PassThru -RedirectStandardOutput (Join-Path $logsDir "central-backend.out.log") -RedirectStandardError (Join-Path $logsDir "central-backend.err.log")
    Wait-ForHttp "http://127.0.0.1:8000/health/ready" 60 "Central backend" "central" "aeroguard_central_test"

    Write-Host "Starting Legacy Website backend on http://127.0.0.1:8002..."
    $legacyProcess = Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-Command",
        "& { `$env:AEROGUARD_RUNTIME_PROFILE='legacy'; `$env:AEROGUARD_ALLOW_LEGACY_PROFILE='1'; `$env:ENVIRONMENT='development'; `$env:AEROGUARD_DEV_CENTRAL_ORIGIN='http://127.0.0.1:8000'; `$env:AEROGUARD_LEGACY_ASSERTION_PRIVATE_KEY_PATH='$legacyPrivateKeyPath'; `$env:AEROGUARD_LEGACY_ASSERTION_KID='$assertionKid'; Remove-Item Env:AEROGUARD_CENTRAL_DATABASE_URL -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_LOCAL_DATABASE_URL -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_CENTRAL_ASSERTION_PUBLIC_KEY_PATH -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_CENTRAL_ASSERTION_KID -ErrorAction SilentlyContinue; & '$pythonPath' -m uvicorn app.main:app --host 127.0.0.1 --port 8002 --reload }"
    ) -WorkingDirectory $backendDir -PassThru -RedirectStandardOutput (Join-Path $logsDir "legacy-backend.out.log") -RedirectStandardError (Join-Path $logsDir "legacy-backend.err.log")
    Wait-ForHttp "http://127.0.0.1:8002/health/ready" 60 "Legacy Website backend" "legacy" "aeroguard_db"

    $frontendProcess = Start-Process -FilePath "powershell.exe" -ArgumentList @(
        "-NoProfile",
        "-ExecutionPolicy", "Bypass",
        "-Command",
        "& { `$env:VITE_AEROGUARD_APP_MODE='website'; Remove-Item Env:AEROGUARD_CENTRAL_DATABASE_URL -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_LOCAL_DATABASE_URL -ErrorAction SilentlyContinue; Remove-Item Env:DATABASE_URL -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_LEGACY_ASSERTION_PRIVATE_KEY_PATH -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_LEGACY_ASSERTION_KID -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_CENTRAL_ASSERTION_PUBLIC_KEY_PATH -ErrorAction SilentlyContinue; Remove-Item Env:AEROGUARD_CENTRAL_ASSERTION_KID -ErrorAction SilentlyContinue; & npm run dev -- --host 127.0.0.1 --port 5174 --strictPort }"
    ) -WorkingDirectory $frontendDir -PassThru -RedirectStandardOutput (Join-Path $logsDir "website-vite.out.log") -RedirectStandardError (Join-Path $logsDir "website-vite.err.log")

    try {
        Write-Host "Starting website Vite on http://127.0.0.1:5174..."
        Wait-ForHttp "http://127.0.0.1:5174" 60 "Website frontend"

        Write-Host "Starting Desktop development stack..."
        & $desktopLauncher
    } finally {
        if ($frontendProcess -and -not $frontendProcess.HasExited) {
            Stop-Process -Id $frontendProcess.Id -Force
        }
    }
} finally {
    if ($legacyProcess -and -not $legacyProcess.HasExited) {
        Stop-Process -Id $legacyProcess.Id -Force
    }
    if ($centralProcess -and -not $centralProcess.HasExited) {
        Stop-Process -Id $centralProcess.Id -Force
    }
}
