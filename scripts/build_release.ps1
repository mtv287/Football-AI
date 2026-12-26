# Clean Windows release build script for FOOTBALL AI (Tauri v2 NSIS + standalone exe).
# Windows PowerShell 5.1 compatible (uses `;` and explicit `$LASTEXITCODE` checks).
param(
    [switch]$SkipTests,
    [switch]$NoBundle,
    [string]$OutDir = "dist\release-v1.0.0"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$ExpectedVersion = "1.0.0"
$EscapedVersion = [regex]::Escape($ExpectedVersion)

function Assert-ExitCode {
    param([string]$Step)
    if ($LASTEXITCODE -ne 0) {
        throw "Step failed ($Step) with exit code $LASTEXITCODE"
    }
}

function Assert-JsonVersion {
    param([string]$Path, [string]$Label)
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "Missing manifest: $Path"
    }
    $data = Get-Content -LiteralPath $Path -Raw -Encoding UTF8 | ConvertFrom-Json
    if ($data.version -ne $ExpectedVersion) {
        throw "Manifest version mismatch in $Label ($Path); expected $ExpectedVersion, got '$($data.version)'"
    }
}

function Assert-AnchoredRegexVersion {
    param([string]$Path, [string]$Pattern, [string]$Label)
    if (-not (Test-Path -LiteralPath $Path)) {
        throw "Missing manifest: $Path"
    }
    $content = Get-Content -LiteralPath $Path -Raw -Encoding UTF8
    if ($content -notmatch $Pattern) {
        throw "Manifest version mismatch in $Label ($Path); expected $ExpectedVersion"
    }
}

function Resolve-SafeOutDir {
    param([string]$Requested)
    if ([string]::IsNullOrWhiteSpace($Requested) -or $Requested -match '[\*\?]') {
        throw "Invalid -OutDir '$Requested': must be a non-empty path without wildcards."
    }
    $DistRoot = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot "dist"))
    $DistPrefix = $DistRoot.TrimEnd('\', '/') + [System.IO.Path]::DirectorySeparatorChar
    $Candidate = if ([System.IO.Path]::IsPathRooted($Requested)) {
        [System.IO.Path]::GetFullPath($Requested)
    } else {
        [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $Requested))
    }
    if (-not $Candidate.StartsWith($DistPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing unsafe -OutDir '$Requested': must be a strict subdirectory inside '$DistRoot'."
    }
    if (Test-Path -LiteralPath $Candidate) {
        $existing = Get-Item -LiteralPath $Candidate -Force
        if (($existing.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing unsafe -OutDir '$Candidate': path is a symlink or junction."
        }
    }
    return $Candidate
}

$TargetOut = Resolve-SafeOutDir -Requested $OutDir

Write-Host "==> FOOTBALL AI Release Build (v$ExpectedVersion)" -ForegroundColor Cyan
Write-Host "    Repo root: $RepoRoot"
Write-Host "    Staging dir: $TargetOut"

# 1. Verify required toolchains & version alignment across all 5 manifests.
$VenvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
$VenvRuff = Join-Path $RepoRoot "backend\.venv\Scripts\ruff.exe"
if (-not (Test-Path -LiteralPath $VenvPython)) { throw "Missing backend virtual environment: $VenvPython" }
if (-not $SkipTests -and -not (Test-Path -LiteralPath $VenvRuff)) { throw "Missing ruff in venv: $VenvRuff" }
Get-Command node, npm, cargo, rustc -ErrorAction Stop | Out-Null

Assert-AnchoredRegexVersion (Join-Path $RepoRoot "backend\app\__init__.py") "(?m)^__version__\s*=\s*""$EscapedVersion""\s*$" "backend/__init__.py"
Assert-AnchoredRegexVersion (Join-Path $RepoRoot "backend\pyproject.toml") "(?ms)\[project\].*?^version\s*=\s*""$EscapedVersion""\s*$" "backend/pyproject.toml"
Assert-JsonVersion (Join-Path $RepoRoot "frontend\package.json") "frontend/package.json"
Assert-AnchoredRegexVersion (Join-Path $RepoRoot "frontend\src-tauri\Cargo.toml") "(?ms)\[package\].*?^version\s*=\s*""$EscapedVersion""\s*$" "src-tauri/Cargo.toml"
Assert-JsonVersion (Join-Path $RepoRoot "frontend\src-tauri\tauri.conf.json") "tauri.conf.json"
Write-Host "[OK] All 5 release manifests match version $ExpectedVersion" -ForegroundColor Green

# 2. Automated quality gates (unless -SkipTests).
if (-not $SkipTests) {
    Write-Host "==> Running backend pytest & ruff..." -ForegroundColor Cyan
    Push-Location -LiteralPath (Join-Path $RepoRoot "backend")
    try {
        & $VenvPython -m pytest -q
        Assert-ExitCode "backend pytest"
        & $VenvRuff check app tests ..\scripts
        Assert-ExitCode "backend ruff"
    } finally {
        Pop-Location
    }

    Write-Host "==> Running frontend typecheck, lint, & Vitest..." -ForegroundColor Cyan
    Push-Location -LiteralPath (Join-Path $RepoRoot "frontend")
    try {
        npm run typecheck
        Assert-ExitCode "frontend typecheck"
        npm run lint
        Assert-ExitCode "frontend lint"
        npm run test
        Assert-ExitCode "frontend vitest"
    } finally {
        Pop-Location
    }

    Write-Host "==> Running Rust fmt, tests, & clippy..." -ForegroundColor Cyan
    Push-Location -LiteralPath (Join-Path $RepoRoot "frontend\src-tauri")
    try {
        cargo fmt --check
        Assert-ExitCode "cargo fmt"
        cargo test --lib
        Assert-ExitCode "cargo test"
        cargo clippy --all-targets -- -D warnings
        Assert-ExitCode "cargo clippy"
    } finally {
        Pop-Location
    }
}

# 3. Clean stale static export & stale NSIS installers before building.
$FrontendOut = Join-Path $RepoRoot "frontend\out"
if (Test-Path -LiteralPath $FrontendOut) {
    Write-Host "==> Cleaning stale frontend\out..." -ForegroundColor Cyan
    Remove-Item -LiteralPath $FrontendOut -Recurse -Force
}

$NsisDir = Join-Path $RepoRoot "frontend\src-tauri\target\release\bundle\nsis"
if (-not $NoBundle -and (Test-Path -LiteralPath $NsisDir)) {
    Write-Host "==> Cleaning stale NSIS installers..." -ForegroundColor Cyan
    Remove-Item -LiteralPath $NsisDir -Recurse -Force
}

Write-Host "==> Building Tauri v2 desktop release..." -ForegroundColor Cyan
Push-Location -LiteralPath (Join-Path $RepoRoot "frontend")
try {
    if ($NoBundle) {
        npm run tauri -- build --no-bundle
        Assert-ExitCode "tauri build --no-bundle"
    } else {
        npm run tauri -- build --bundles nsis
        Assert-ExitCode "tauri build --bundles nsis"
    }
} finally {
    Pop-Location
}

# 4. Stage release artifacts cleanly & emit SHA-256 checksums.
if (Test-Path -LiteralPath $TargetOut) {
    Remove-Item -LiteralPath $TargetOut -Recurse -Force
}
[void][System.IO.Directory]::CreateDirectory($TargetOut)

$DesktopExe = Join-Path $RepoRoot "frontend\src-tauri\target\release\football-ai-desktop.exe"
if (-not (Test-Path -LiteralPath $DesktopExe)) {
    throw "Expected release executable missing: $DesktopExe"
}
Copy-Item -LiteralPath $DesktopExe -Destination $TargetOut -Force

if (-not $NoBundle) {
    $Installers = @(Get-ChildItem -LiteralPath $NsisDir -File -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -like "*_${ExpectedVersion}_*.exe"
    })
    if ($Installers.Count -eq 0) {
        throw "No NSIS setup executable matching '*_${ExpectedVersion}_*.exe' found in $NsisDir"
    }
    foreach ($inst in $Installers) {
        Copy-Item -LiteralPath $inst.FullName -Destination $TargetOut -Force
    }
}

# Guardrail: verify zero sensitive/runtime data files slipped into the staging folder (including hidden).
$Forbidden = @(Get-ChildItem -LiteralPath $TargetOut -Recurse -Force -File | Where-Object {
    $_.Name -match '(^|\.)env(\.|$)|\.(db|db-wal|db-shm|sqlite|sqlite3|sqlite-wal|sqlite-shm|mp4|mov|mkv|avi|pt|onnx|key|pem|pfx|p12|crt|jks|log)$'
})
if ($Forbidden.Count -gt 0) {
    $badNames = ($Forbidden | ForEach-Object { $_.Name }) -join ", "
    throw "Refusing release output: forbidden runtime/secret file staged: $badNames"
}

$ChecksumsPath = Join-Path $TargetOut "SHA256SUMS.txt"
$ArtifactFiles = @(Get-ChildItem -LiteralPath $TargetOut -File | Where-Object { $_.Name -ne "SHA256SUMS.txt" } | Sort-Object Name)
$Lines = foreach ($file in $ArtifactFiles) {
    $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
    "$hash  $($file.Name)"
}
$Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
[System.IO.File]::WriteAllLines($ChecksumsPath, $Lines, $Utf8NoBom)

Write-Host ""
Write-Host "==> Release artifacts staged in: $TargetOut" -ForegroundColor Green
foreach ($file in $ArtifactFiles) {
    $mb = [Math]::Round($file.Length / 1MB, 2)
    Write-Host ("    {0} ({1} MB)" -f $file.Name, $mb)
}
Write-Host "    SHA256SUMS.txt:"
Get-Content -LiteralPath $ChecksumsPath -Encoding UTF8 | ForEach-Object { Write-Host "      $_" }
