param(
    [string]$TargetDir = "$PSScriptRoot\..\.cache\openbao-repo",
    [switch]$Force
)

$ErrorActionPreference = "Stop"
$ResolvedTarget = [System.IO.Path]::GetFullPath($TargetDir)

if ($Force -and (Test-Path $ResolvedTarget)) {
    Write-Host "Removing existing OpenBao checkout at $ResolvedTarget..."
    Remove-Item -Recurse -Force $ResolvedTarget
}

if (-not (Test-Path (Join-Path $ResolvedTarget ".git"))) {
    $ParentDir = Split-Path -Parent $ResolvedTarget
    if (-not (Test-Path $ParentDir)) {
        New-Item -ItemType Directory -Path $ParentDir -Force | Out-Null
    }

    Write-Host "Cloning openbao/openbao (shallow sparse checkout) into $ResolvedTarget..."
    git clone --depth 1 --filter=blob:none --sparse https://github.com/openbao/openbao.git "$ResolvedTarget"
    if ($LASTEXITCODE -ne 0) {
        throw "git clone failed with exit code $LASTEXITCODE"
    }

    git -C "$ResolvedTarget" sparse-checkout set --no-cone `
        /CODEOWNERS `
        /CHANGELOG.md `
        /internal/builtin/database/ `
        /internal/builtin/logical/ssh/ `
        /website/content/docs/secrets/databases/ `
        /website/content/docs/secrets/ssh/
    if ($LASTEXITCODE -ne 0) {
        throw "git sparse-checkout set failed with exit code $LASTEXITCODE"
    }
}
else {
    Write-Host "OpenBao repo already present at $ResolvedTarget. Ensuring sparse-checkout paths..."
    git -C "$ResolvedTarget" sparse-checkout set --no-cone `
        /CODEOWNERS `
        /CHANGELOG.md `
        /internal/builtin/database/ `
        /internal/builtin/logical/ssh/ `
        /website/content/docs/secrets/databases/ `
        /website/content/docs/secrets/ssh/
    git -C "$ResolvedTarget" status --short
}

Write-Host "`n--- OpenBao Sparse Checkout Summary ---"
foreach ($RelPath in @(
    "CODEOWNERS",
    "internal/builtin/database/postgresql",
    "internal/builtin/logical/ssh",
    "website/content/docs/secrets/databases",
    "website/content/docs/secrets/ssh"
)) {
    $Full = Join-Path $ResolvedTarget $RelPath
    $Exists = Test-Path $Full
    Write-Host ("{0,-42} : {1}" -f $RelPath, $Exists)
}
