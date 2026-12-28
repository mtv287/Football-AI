# Clean Windows portable ZIP release build script for FOOTBALL AI (Tauri v2).
# Windows PowerShell 5.1 compatible (uses `;` and explicit `$LASTEXITCODE` checks).
param(
    [switch]$SkipTests,
    [switch]$IncludeNsis,
    [string]$OutDir = "dist\release-v2.5.4"
)

Set-StrictMode -Version Latest
$ErrorActionPreference = "Stop"
Add-Type -AssemblyName System.IO.Compression.FileSystem

$RepoRoot = (Resolve-Path -LiteralPath (Join-Path $PSScriptRoot "..")).Path
$ExpectedVersion = "2.5.4"
$EscapedVersion = [regex]::Escape($ExpectedVersion)
$PortableZipName = "FootballAI-win64x.zip"
$PortableExeName = "FOOTBALL AI.exe"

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

function Assert-NotReparsePoint {
    param([string]$Path, [string]$Label)
    if (Test-Path -LiteralPath $Path) {
        $item = Get-Item -LiteralPath $Path -Force
        if (($item.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            throw "Refusing unsafe $Label '$Path': path is a symlink or junction."
        }
    }
}

function Resolve-SafeOutDir {
    param([string]$Requested)
    if ([string]::IsNullOrWhiteSpace($Requested) -or $Requested -match '[\*\?]') {
        throw "Invalid -OutDir '$Requested': must be a non-empty path without wildcards."
    }
    if ($Requested -match '(?<!^[A-Za-z]):') {
        throw "Invalid -OutDir '$Requested': alternate data stream syntax is forbidden."
    }
    $DistRoot = [System.IO.Path]::GetFullPath((Join-Path $RepoRoot "dist"))
    Assert-NotReparsePoint -Path $DistRoot -Label "dist root"
    $DistPrefix = $DistRoot.TrimEnd('\', '/') + [System.IO.Path]::DirectorySeparatorChar
    $Candidate = if ([System.IO.Path]::IsPathRooted($Requested)) {
        [System.IO.Path]::GetFullPath($Requested)
    } else {
        [System.IO.Path]::GetFullPath((Join-Path $RepoRoot $Requested))
    }
    if (-not $Candidate.StartsWith($DistPrefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing unsafe -OutDir '$Requested': must be a strict subdirectory inside '$DistRoot'."
    }
    # Check every path component from $DistRoot through $Candidate for symlinks/junctions.
    $relative = $Candidate.Substring($DistPrefix.Length)
    $current = $DistRoot
    foreach ($segment in $relative.Split([char[]]@('\', '/'), [System.StringSplitOptions]::RemoveEmptyEntries)) {
        $current = Join-Path $current $segment
        Assert-NotReparsePoint -Path $current -Label "-OutDir component"
    }
    return $Candidate
}

function Write-ChecksumsFile {
    param([string]$BaseDir, [string]$ChecksumsPath)
    $PrefixLen = $BaseDir.TrimEnd('\', '/').Length + 1
    $Files = @(Get-ChildItem -LiteralPath $BaseDir -Recurse -Force -File | Where-Object {
        $_.FullName -ne $ChecksumsPath
    } | Sort-Object { $_.FullName.Substring($PrefixLen).Replace('\', '/') })
    $Lines = foreach ($file in $Files) {
        $rel = $file.FullName.Substring($PrefixLen).Replace('\', '/')
        $hash = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).Hash.ToLowerInvariant()
        "$hash  $rel"
    }
    $Utf8NoBom = New-Object System.Text.UTF8Encoding($false)
    [System.IO.File]::WriteAllLines($ChecksumsPath, $Lines, $Utf8NoBom)
    return $Files
}

function Copy-CleanTree {
    param(
        [string]$SourceDir,
        [string]$DestDir,
        [string[]]$ExcludedDirNames = @("__pycache__", ".venv", ".pytest_cache", ".ruff_cache"),
        [string[]]$ExcludedExtensions = @(".pyc", ".pyo", ".pyd")
    )
    [void][System.IO.Directory]::CreateDirectory($DestDir)
    foreach ($entry in Get-ChildItem -LiteralPath $SourceDir -Force) {
        if (($entry.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0) {
            continue
        }
        if ($entry.PSIsContainer) {
            if ($ExcludedDirNames -contains $entry.Name -or $entry.Name.EndsWith(".egg-info")) {
                continue
            }
            Copy-CleanTree -SourceDir $entry.FullName -DestDir (Join-Path $DestDir $entry.Name) `
                -ExcludedDirNames $ExcludedDirNames -ExcludedExtensions $ExcludedExtensions
        } else {
            if ($ExcludedExtensions -contains $entry.Extension.ToLowerInvariant()) {
                continue
            }
            if ($entry.Name -match '(^|\.)env(\.|rc$|$)') {
                continue
            }
            Copy-Item -LiteralPath $entry.FullName -Destination (Join-Path $DestDir $entry.Name) -Force
        }
    }
}

function Assert-NoForbiddenFiles {
    param([string]$RootDir)
    $ReparseItems = @(Get-ChildItem -LiteralPath $RootDir -Recurse -Force | Where-Object {
        ($_.Attributes -band [System.IO.FileAttributes]::ReparsePoint) -ne 0
    })
    if ($ReparseItems.Count -gt 0) {
        $badPaths = ($ReparseItems | ForEach-Object { $_.FullName }) -join ", "
        throw "Refusing release output: symlink/junction staged: $badPaths"
    }
    $ForbiddenDirs = @(Get-ChildItem -LiteralPath $RootDir -Recurse -Force -Directory | Where-Object {
        $_.Name -in @(".venv", "venv", "node_modules", "__pycache__", ".pytest_cache", ".ruff_cache", ".mypy_cache", ".git", ".ssh", ".aws")
    })
    if ($ForbiddenDirs.Count -gt 0) {
        $badDirs = ($ForbiddenDirs | ForEach-Object { $_.FullName }) -join ", "
        throw "Refusing release output: forbidden directory staged: $badDirs"
    }
    $Forbidden = @(Get-ChildItem -LiteralPath $RootDir -Recurse -Force -File | Where-Object {
        $_.Name -match '(^|\.)env(\.|rc$|$)|^(id_rsa|id_ed25519|credentials\.json|service-account.*\.json|\.npmrc|\.pypirc|\.netrc|\.htpasswd)$|\.(pyc|pyo|pyd|dll|so|db|db-wal|db-shm|db-journal|sqlite|sqlite-wal|sqlite-shm|sqlite-journal|sqlite3|sqlite3-wal|sqlite3-shm|sqlite3-journal|mp4|mov|mkv|avi|webm|flv|wmv|pt|pth|ckpt|safetensors|gguf|weights|h5|pb|tflite|onnx|key|pem|pfx|p12|crt|cer|der|csr|pk8|gpg|asc|ppk|kdbx|jks|log)$'
    })
    if ($Forbidden.Count -gt 0) {
        $badNames = ($Forbidden | ForEach-Object { $_.Name }) -join ", "
        throw "Refusing release output: forbidden runtime/secret file staged: $badNames"
    }
}

$TargetOut = Resolve-SafeOutDir -Requested $OutDir

Write-Host "==> FOOTBALL AI Portable Release Build (v$ExpectedVersion)" -ForegroundColor Cyan
Write-Host "    Repo root: $RepoRoot"
Write-Host "    Output dir: $TargetOut"

# 1. Verify required toolchains & version alignment across all 5 manifests.
$VenvPython = Join-Path $RepoRoot "backend\.venv\Scripts\python.exe"
$VenvRuff = Join-Path $RepoRoot "backend\.venv\Scripts\ruff.exe"
if (-not (Test-Path -LiteralPath $VenvPython)) { throw "Missing backend virtual environment: $VenvPython" }
if (-not $SkipTests -and -not (Test-Path -LiteralPath $VenvRuff)) { throw "Missing ruff in venv: $VenvRuff" }
Get-Command node, npm, cargo, rustc -ErrorAction Stop | Out-Null

Assert-AnchoredRegexVersion (Join-Path $RepoRoot "backend\app\__init__.py") "(?m)^__version__\s*=\s*""$EscapedVersion""\s*$" "backend/__init__.py"
Assert-AnchoredRegexVersion (Join-Path $RepoRoot "backend\pyproject.toml") ('(?ms)^\[project\]\s*$(?:(?!^\[).)*?^version\s*=\s*"' + $EscapedVersion + '"\s*$') "backend/pyproject.toml"
Assert-JsonVersion (Join-Path $RepoRoot "frontend\package.json") "frontend/package.json"
Assert-AnchoredRegexVersion (Join-Path $RepoRoot "frontend\src-tauri\Cargo.toml") ('(?ms)^\[package\]\s*$(?:(?!^\[).)*?^version\s*=\s*"' + $EscapedVersion + '"\s*$') "src-tauri/Cargo.toml"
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

# 3. Clean stale static export & optional stale NSIS installers before building.
$FrontendOut = Join-Path $RepoRoot "frontend\out"
if (Test-Path -LiteralPath $FrontendOut) {
    Write-Host "==> Cleaning stale frontend\out..." -ForegroundColor Cyan
    Remove-Item -LiteralPath $FrontendOut -Recurse -Force
}

$NsisDir = Join-Path $RepoRoot "frontend\src-tauri\target\release\bundle\nsis"
if ($IncludeNsis -and (Test-Path -LiteralPath $NsisDir)) {
    Write-Host "==> Cleaning stale NSIS installers..." -ForegroundColor Cyan
    Remove-Item -LiteralPath $NsisDir -Recurse -Force
}

Write-Host "==> Building Tauri v2 desktop release..." -ForegroundColor Cyan
Push-Location -LiteralPath (Join-Path $RepoRoot "frontend")
try {
    if ($IncludeNsis) {
        npm run tauri -- build --bundles nsis
        Assert-ExitCode "tauri build --bundles nsis"
    } else {
        npm run tauri -- build --no-bundle
        Assert-ExitCode "tauri build --no-bundle"
    }
} finally {
    Pop-Location
}

# 4. Stage clean portable ZIP layout & verify zero forbidden files.
if (Test-Path -LiteralPath $TargetOut) {
    Remove-Item -LiteralPath $TargetOut -Recurse -Force
}
[void][System.IO.Directory]::CreateDirectory($TargetOut)

$StageDir = Join-Path $TargetOut "_stage"
[void][System.IO.Directory]::CreateDirectory($StageDir)

$DesktopExe = Join-Path $RepoRoot "frontend\src-tauri\target\release\football-ai-desktop.exe"
if (-not (Test-Path -LiteralPath $DesktopExe)) {
    throw "Expected release executable missing: $DesktopExe"
}
Copy-Item -LiteralPath $DesktopExe -Destination (Join-Path $StageDir $PortableExeName) -Force

# Clean backend source (no .venv, .env, __pycache__, tests, egg-info, or DBs).
$StageBackend = Join-Path $StageDir "backend"
[void][System.IO.Directory]::CreateDirectory($StageBackend)
Copy-CleanTree -SourceDir (Join-Path $RepoRoot "backend\app") -DestDir (Join-Path $StageBackend "app")
Copy-Item -LiteralPath (Join-Path $RepoRoot "backend\pyproject.toml") -Destination (Join-Path $StageBackend "pyproject.toml") -Force

# Helper scripts (Python benchmarks & env verifier).
$StageScripts = Join-Path $StageDir "scripts"
[void][System.IO.Directory]::CreateDirectory($StageScripts)
foreach ($pyScript in Get-ChildItem -LiteralPath (Join-Path $RepoRoot "scripts") -File -Filter "*.py") {
    Assert-NotReparsePoint -Path $pyScript.FullName -Label "script file"
    Copy-Item -LiteralPath $pyScript.FullName -Destination (Join-Path $StageScripts $pyScript.Name) -Force
}

# Empty models/ & data/ directories preserved in ZIP via .gitkeep; include models/README.md.
foreach ($emptyDir in @("models", "data")) {
    $dirPath = Join-Path $StageDir $emptyDir
    [void][System.IO.Directory]::CreateDirectory($dirPath)
    [System.IO.File]::WriteAllText((Join-Path $dirPath ".gitkeep"), "")
}
$ModelsReadme = Join-Path $RepoRoot "models\README.md"
if (Test-Path -LiteralPath $ModelsReadme) {
    Assert-NotReparsePoint -Path $ModelsReadme -Label "models/README.md"
    Copy-Item -LiteralPath $ModelsReadme -Destination (Join-Path $StageDir "models\README.md") -Force
}

# Documentation.
Copy-Item -LiteralPath (Join-Path $RepoRoot "README.md") -Destination (Join-Path $StageDir "README.md") -Force

# Guardrail: verify zero sensitive/runtime/cache files slipped into staging.
Assert-NoForbiddenFiles -RootDir $StageDir

# Emit internal SHA256SUMS.txt inside the portable bundle.
$InternalChecksums = Join-Path $StageDir "SHA256SUMS.txt"
$null = Write-ChecksumsFile -BaseDir $StageDir -ChecksumsPath $InternalChecksums

# Create portable ZIP archive.
$ZipPath = Join-Path $TargetOut $PortableZipName
Write-Host "==> Packaging portable ZIP: $ZipPath" -ForegroundColor Cyan
[System.IO.Compression.ZipFile]::CreateFromDirectory(
    $StageDir,
    $ZipPath,
    [System.IO.Compression.CompressionLevel]::Optimal,
    $false
)

# Clean staging directory after packaging.
Remove-Item -LiteralPath $StageDir -Recurse -Force

# Optional NSIS installer alongside ZIP.
if ($IncludeNsis) {
    $Installers = @(Get-ChildItem -LiteralPath $NsisDir -File -ErrorAction SilentlyContinue | Where-Object {
        $_.Name -like "*_${ExpectedVersion}_*.exe"
    })
    if ($Installers.Count -eq 0) {
        throw "No NSIS setup executable matching '*_${ExpectedVersion}_*.exe' found in $NsisDir"
    }
    foreach ($inst in $Installers) {
        Assert-NotReparsePoint -Path $inst.FullName -Label "NSIS installer"
        Copy-Item -LiteralPath $inst.FullName -Destination $TargetOut -Force
    }
}

# Emit outer SHA256SUMS.txt for release distribution artifacts.
$OuterChecksums = Join-Path $TargetOut "SHA256SUMS.txt"
$ArtifactFiles = Write-ChecksumsFile -BaseDir $TargetOut -ChecksumsPath $OuterChecksums

Write-Host ""
Write-Host "==> Release artifacts staged in: $TargetOut" -ForegroundColor Green
foreach ($file in $ArtifactFiles) {
    $mb = [Math]::Round($file.Length / 1MB, 2)
    Write-Host ("    {0} ({1} MB)" -f $file.Name, $mb)
}
Write-Host "    SHA256SUMS.txt:"
Get-Content -LiteralPath $OuterChecksums -Encoding UTF8 | ForEach-Object { Write-Host "      $_" }
