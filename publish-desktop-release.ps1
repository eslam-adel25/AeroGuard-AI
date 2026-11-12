[CmdletBinding()]
param(
    [Parameter(Mandatory = $true)]
    [string]$Version,
    [switch]$DryRun
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"

$defaultProfile = "aeroguard-r2"
$defaultRegion = "auto"

function Assert-CommandAvailable {
    param([string]$Name)
    if (-not (Get-Command $Name -ErrorAction SilentlyContinue)) {
        throw "Required command '$Name' is not available on PATH."
    }
}

function Test-SemanticVersion {
    param([string]$Value)
    return $Value -match '^(0|[1-9]\d*)\.(0|[1-9]\d*)\.(0|[1-9]\d*)(?:-([0-9A-Za-z.-]+))?(?:\+[0-9A-Za-z.-]+)?$'
}

function ConvertTo-NormalizedAbsolutePath {
    param([Parameter(Mandatory = $true)][string]$Path)

    $normalizedPath = [System.IO.Path]::GetFullPath($Path)
    $rootPath = [System.IO.Path]::GetPathRoot($normalizedPath)
    while (
        $normalizedPath.Length -gt $rootPath.Length -and
        ($normalizedPath.EndsWith([System.IO.Path]::DirectorySeparatorChar) -or
            $normalizedPath.EndsWith([System.IO.Path]::AltDirectorySeparatorChar))
    ) {
        $normalizedPath = $normalizedPath.Substring(0, $normalizedPath.Length - 1)
    }
    return $normalizedPath
}

function Test-RepositoryRootPath {
    param(
        [Parameter(Mandatory = $true)][string]$Candidate,
        [Parameter(Mandatory = $true)][string]$Expected
    )

    $candidatePath = ConvertTo-NormalizedAbsolutePath -Path $Candidate
    $expectedPath = ConvertTo-NormalizedAbsolutePath -Path $Expected
    return [string]::Equals(
        $candidatePath,
        $expectedPath,
        [System.StringComparison]::OrdinalIgnoreCase
    )
}

if (-not (Test-SemanticVersion -Value $Version)) {
    throw "Version '$Version' is not a valid semantic version."
}

$scriptPath = (Resolve-Path -LiteralPath $MyInvocation.MyCommand.Path -ErrorAction Stop).Path
$repoRoot = Split-Path -Parent $scriptPath
$gitRoot = (& git -C $repoRoot rev-parse --show-toplevel 2>$null).Trim()
if (-not $gitRoot) {
    throw "This script must be run inside the AeroGuard repository."
}
if (-not (Test-RepositoryRootPath -Candidate $gitRoot -Expected $repoRoot)) {
    throw "The script is expected to run from the repository root: $repoRoot"
}
if (-not (Test-RepositoryRootPath -Candidate (Get-Location).Path -Expected $repoRoot)) {
    throw "Run this release script from its repository root: $repoRoot"
}

$branch = (& git -C $repoRoot branch --show-current 2>$null).Trim()
if (-not $branch) {
    throw "Unable to determine the current Git branch."
}
Write-Host "Release workflow: branch=$branch version=$Version dryRun=$DryRun"

$dirty = (& git -C $repoRoot status --porcelain)
if ($dirty) {
    Write-Warning "Working tree has uncommitted changes. Existing user changes are preserved and not reset."
}

$packageJsonPath = Join-Path $repoRoot "frontend\package.json"
if (-not (Test-Path $packageJsonPath)) {
    throw "frontend/package.json is missing."
}
$packageVersion = (Get-Content -Path $packageJsonPath -Raw | ConvertFrom-Json).version
if ($packageVersion -and $packageVersion -ne $Version) {
    Write-Warning "frontend/package.json version is '$packageVersion'; requested release version is '$Version'."
}

Assert-CommandAvailable -Name "git"
Assert-CommandAvailable -Name "python"
Assert-CommandAvailable -Name "aws"

$env:AWS_PROFILE = $defaultProfile
$env:AWS_DEFAULT_REGION = $defaultRegion
$profiles = @(& aws configure list-profiles 2>$null)
if (-not ($profiles | Where-Object { $_.Trim() -eq $defaultProfile })) {
    throw "AWS CLI profile '$defaultProfile' is not configured on this Windows machine. Configure it once outside the repository before running the release pipeline."
}

$frontendRoot = Join-Path $repoRoot "frontend"
$artifactDir = Join-Path $frontendRoot "release"
$artifactName = "AeroGuard-AI-$Version-Windows-x64-Setup.exe"
$artifactPath = Join-Path $artifactDir $artifactName

if (-not (Test-Path $artifactPath)) {
    $matching = Get-ChildItem -Path $artifactDir -Recurse -File -Filter "AeroGuard-AI-$Version-Windows-x64-Setup.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($matching) {
        $artifactPath = $matching.FullName
    }
}

if (-not (Test-Path $artifactPath)) {
    if ($DryRun) {
        throw "DryRun cannot continue because installer '$artifactName' is missing. DryRun will not build the installer."
    }
    Write-Host "Building the Windows x64 installer for version $Version..."
    & npm --prefix $frontendRoot run dist:win
    if ($LASTEXITCODE -ne 0) {
        throw "Windows installer build failed."
    }
    $matching = Get-ChildItem -Path $artifactDir -Recurse -File -Filter "AeroGuard-AI-$Version-Windows-x64-Setup.exe" -ErrorAction SilentlyContinue | Select-Object -First 1
    if ($matching) {
        $artifactPath = $matching.FullName
    }
}
if (-not (Test-Path $artifactPath)) {
    throw "Installer '$artifactName' was not found under '$artifactDir'. Build or package it before upload."
}

$artifactSize = (Get-Item -Path $artifactPath).Length
$fileHash = (Get-FileHash -Path $artifactPath -Algorithm SHA256).Hash.ToLowerInvariant()
$artifactOrigin = $env:AEROGUARD_RELEASE_ARTIFACT_ORIGIN
if (-not $artifactOrigin) {
    $artifactOrigin = "https://downloads.example.test"
}
$artifactOrigin = $artifactOrigin.TrimEnd('/')
$releaseTimestamp = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ss.fffZ")
$expiresAt = (Get-Date).ToUniversalTime().AddDays(30).ToString("yyyy-MM-ddTHH:mm:ss.fffZ")
$manifestPath = Join-Path $repoRoot "backend\releases\$Version.manifest.json"
if (-not $DryRun) {
    New-Item -ItemType Directory -Path (Split-Path -Parent $manifestPath) -Force | Out-Null
}

$manifest = [ordered]@{
    schemaVersion = 1
    productId = "com.aeroguard.ai.desktop"
    platform = "win32"
    architecture = "x64"
    version = $Version
    minimumSupportedVersion = "1.0.0"
    channel = "stable"
    releaseTimestamp = $releaseTimestamp
    expiresAt = $expiresAt
    artifactUrl = "$artifactOrigin/releases/$Version/$fileHash/$artifactName"
    artifactSha256 = $fileHash
    artifactSize = [int]$artifactSize
    minimumLocalRuntimeVersion = "1.0.0"
    minimumLocalSchemaVersion = "local-1"
    releaseNotes = "AeroGuard AI $Version release."
    mandatory = $false
}
$manifestJson = $manifest | ConvertTo-Json -Depth 10
if (-not $DryRun) {
    Set-Content -Path $manifestPath -Value $manifestJson -Encoding utf8
}

if ($DryRun) {
    Write-Host "Prepared unsigned manifest in memory; no manifest file was written."
} else {
    Write-Host "Prepared unsigned manifest: $manifestPath"
}
Write-Host "Artifact: $artifactPath"
Write-Host "Manifest SHA-256: $fileHash"
Write-Host "Artifact size: $artifactSize bytes"

if ($DryRun) {
    Write-Host "Dry run succeeded. No upload or Central publication was attempted."
    Write-Host "Storage target: $artifactOrigin/releases/$Version/$fileHash/$artifactName"
    return
}

$python = (Get-Command python).Source
& $python "$repoRoot\backend\scripts\upload_desktop_release.py" $manifestPath $artifactPath
if ($LASTEXITCODE -ne 0) {
    throw "Desktop release upload failed. Inspect the environment and trusted release configuration before retrying."
}

Write-Host "Release upload and Central registration completed successfully for $Version."
