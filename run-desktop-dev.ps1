$ErrorActionPreference = "Stop"

$repoRoot = (Resolve-Path $PSScriptRoot).Path
$backendDir = Join-Path $repoRoot "backend"
$frontendDir = Join-Path $repoRoot "frontend"
$backendEnvPath = Join-Path $backendDir ".env"
$preflightPath = Join-Path $backendDir "scripts\check_desktop_local_database.py"

if (-not (Test-Path $backendEnvPath -PathType Leaf)) {
    throw "Missing backend/.env. The Desktop Local runtime requires the existing database configuration."
}
if (-not (Test-Path $preflightPath -PathType Leaf)) {
    throw "Missing the Local database preflight script: $preflightPath"
}

$pythonPath = Join-Path $backendDir ".venv\Scripts\python.exe"
if (-not (Test-Path $pythonPath -PathType Leaf)) {
    $pythonCommand = Get-Command python -ErrorAction SilentlyContinue
    if (-not $pythonCommand) {
        throw "Python was not found. Create/use the backend virtual environment or install Python before starting Desktop."
    }
    $pythonPath = $pythonCommand.Source
}

foreach ($port in @(8001, 5175)) {
    $listeners = Get-NetTCPConnection -State Listen -LocalPort $port -ErrorAction SilentlyContinue
    if ($listeners) {
        throw "Required Desktop port $port is already in use. No existing process was stopped."
    }
}

Write-Host "Checking the Local Desktop database (read-only)..."
$previousErrorActionPreference = $ErrorActionPreference
$databaseAndKeyVariables = @(
    "DATABASE_URL",
    "AEROGUARD_CENTRAL_DATABASE_URL",
    "AEROGUARD_LEGACY_ASSERTION_PRIVATE_KEY_PATH",
    "AEROGUARD_LEGACY_ASSERTION_KID",
    "AEROGUARD_CENTRAL_ASSERTION_PUBLIC_KEY_PATH",
    "AEROGUARD_CENTRAL_ASSERTION_KID"
)
$previousEnvironment = @{}
foreach ($name in $databaseAndKeyVariables) {
    $previousEnvironment[$name] = @{
        Exists = Test-Path "Env:$name"
        Value = [Environment]::GetEnvironmentVariable($name, "Process")
    }
    Remove-Item "Env:$name" -ErrorAction SilentlyContinue
}
try {
    $ErrorActionPreference = "Continue"
    $preflightOutput = & $pythonPath $preflightPath $backendEnvPath $repoRoot --launcher 2>&1
    $preflightExitCode = $LASTEXITCODE
} finally {
    $ErrorActionPreference = $previousErrorActionPreference
    foreach ($name in $previousEnvironment.Keys) {
        $original = $previousEnvironment[$name]
        if ($original.Exists) {
            Set-Item -Path "Env:$name" -Value ([string]$original.Value)
        } else {
            Remove-Item "Env:$name" -ErrorAction SilentlyContinue
        }
    }
}
if ($preflightExitCode -ne 0) {
    $preflightOutput | ForEach-Object { Write-Host $_ }
    throw "Local database preflight failed. See the diagnostic above. No database changes were made."
}

try {
    $jsonResult = $preflightOutput |
        Where-Object { ([string]$_).TrimStart().StartsWith("{") } |
        Select-Object -Last 1
    $preflight = ([string]$jsonResult) | ConvertFrom-Json -ErrorAction Stop
} catch {
    throw "Local database preflight returned an invalid result. No database changes were made."
}
if ([string]$preflight.database -ne "aeroguard_local" -or [string]::IsNullOrWhiteSpace([string]$preflight.connection_url)) {
    throw "Local database preflight did not confirm aeroguard_local. No database changes were made."
}

$dataRoot = $env:AEROGUARD_DATA_DIR
if ([string]::IsNullOrWhiteSpace($dataRoot)) {
    $dataRoot = Join-Path $env:LOCALAPPDATA "AeroGuard-Dev"
}

Write-Host "Local database is reachable and its ORM schema and migration revision are current."
Write-Host "Starting AeroGuard Desktop in Local Runtime mode..."
Write-Host "- Local data directory: $dataRoot"
Write-Host "- Backend: $backendDir"
Write-Host "- Electron application: $frontendDir"

$environmentChanges = [ordered]@{
    ENVIRONMENT = "development"
    AEROGUARD_RUNTIME_PROFILE = "local"
    DATABASE_URL = ""
    AEROGUARD_LOCAL_DATABASE_URL = [string]$preflight.connection_url
    AEROGUARD_CENTRAL_DATABASE_URL = ""
    AEROGUARD_API_PORT = "8001"
    AEROGUARD_DEV_CENTRAL_ORIGIN = "http://127.0.0.1:8000"
    AEROGUARD_LEGACY_ASSERTION_PRIVATE_KEY_PATH = ""
    AEROGUARD_LEGACY_ASSERTION_KID = ""
    AEROGUARD_CENTRAL_ASSERTION_PUBLIC_KEY_PATH = ""
    AEROGUARD_CENTRAL_ASSERTION_KID = ""
}
if ([string]::IsNullOrWhiteSpace($env:AEROGUARD_DATA_DIR)) {
    $environmentChanges["AEROGUARD_DATA_DIR"] = $dataRoot
}

$originalEnvironment = @{}
foreach ($name in $environmentChanges.Keys) {
    $originalEnvironment[$name] = @{
        Exists = Test-Path "Env:$name"
        Value = [Environment]::GetEnvironmentVariable($name, "Process")
    }
}

$exitCode = 1
$locationPushed = $false
try {
    foreach ($name in $environmentChanges.Keys) {
        Set-Item -Path "Env:$name" -Value ([string]$environmentChanges[$name])
    }

    Push-Location $frontendDir
    $locationPushed = $true
    $npmCommand = Get-Command npm -ErrorAction Stop
    & $npmCommand.Source run electron:dev
    $exitCode = $LASTEXITCODE
} catch {
    Write-Error "Could not start AeroGuard Desktop: $($_.Exception.Message)"
    $exitCode = 1
} finally {
    if ($locationPushed) {
        Pop-Location
    }
    foreach ($name in $originalEnvironment.Keys) {
        $original = $originalEnvironment[$name]
        if ($original.Exists) {
            Set-Item -Path "Env:$name" -Value ([string]$original.Value)
        } else {
            Remove-Item -Path "Env:$name" -ErrorAction SilentlyContinue
        }
    }
}

if ($exitCode -ne 0) {
    throw "AeroGuard Desktop exited with code $exitCode."
}
