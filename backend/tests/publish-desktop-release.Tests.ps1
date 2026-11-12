$scriptPath = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..\..\publish-desktop-release.ps1")).Path
$repositoryRoot = Split-Path -Parent $scriptPath
$tokens = $null
$parseErrors = $null
$ast = [System.Management.Automation.Language.Parser]::ParseFile(
    $scriptPath,
    [ref]$tokens,
    [ref]$parseErrors
)
if ($parseErrors.Count -gt 0) {
    throw "Release script has PowerShell parse errors: $($parseErrors -join '; ')"
}

$functionNames = @("ConvertTo-NormalizedAbsolutePath", "Test-RepositoryRootPath")
$functionAsts = $ast.FindAll(
    {
        param($node)
        $node -is [System.Management.Automation.Language.FunctionDefinitionAst] -and
            $functionNames -contains $node.Name
    },
    $true
)
foreach ($functionAst in $functionAsts) {
    Invoke-Expression $functionAst.Extent.Text
}

if (-not (Test-RepositoryRootPath -Candidate $repositoryRoot.Replace("\", "/") -Expected $repositoryRoot.ToUpperInvariant())) {
    throw "Repository-root regression: Git's forward-slash path was not recognized."
}
$unrelatedRoot = Join-Path ([System.IO.Path]::GetTempPath()) "AeroGuard-Unrelated"
if (Test-RepositoryRootPath -Candidate $unrelatedRoot -Expected $repositoryRoot) {
    throw "Repository-root regression: an unrelated working directory was accepted."
}

Write-Output "Repository-root regression tests passed."
