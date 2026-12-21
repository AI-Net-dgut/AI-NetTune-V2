# Start the AI-NetTune backend with a Python that actually works.
#
# Why this exists:
#   Some machines have multiple Pythons (for example an old conda 3.9 on PATH).
#   The project uses PEP 604 annotations (``dict | None``), which need Python 3.10+.
#   Running `python -m uvicorn main:app` under 3.9 dies with:
#       TypeError: unsupported operand type(s) for |: 'type' and 'NoneType'
#   This script picks a 3.10+ interpreter (including 3.14) and falls back to
#   `python` when no versioned command is available.
#
# Kriging is optional for starting the server, but without PyKrige/scipy
# /api/data/heatmap falls back to grid_mean (no coverage estimate or
# confidence layer). Unless -SkipKrigingSetup is passed, this script checks
# those imports and runs pip once if they are missing. That needs network
# access; if the install fails, the backend still starts in degraded mode.
#
# Usage:
#   powershell -ExecutionPolicy Bypass -File F:\AI-NetTune\AI-NetTune\scripts\start_backend.ps1
#   powershell -ExecutionPolicy Bypass -File ...\start_backend.ps1 -Port 8001
#   powershell -ExecutionPolicy Bypass -File ...\start_backend.ps1 -Reload
#   powershell -ExecutionPolicy Bypass -File ...\start_backend.ps1 -SkipKrigingSetup
#
# NOTE: keep this file ASCII-only. Windows PowerShell 5.1 decodes .ps1 files
#       without a BOM as ANSI, so non-ASCII text can break parsing.

param(
    [int]$Port = 8000,
    [string]$HostAddress = '127.0.0.1',
    # -Reload: auto-restart on .py changes (for development). Off by default for demos.
    [switch]$Reload,
    # -SkipKrigingSetup: do not try to pip install missing PyKrige/scipy.
    [switch]$SkipKrigingSetup
)

$ErrorActionPreference = 'Stop'

$root = Split-Path -Parent (Split-Path -Parent $MyInvocation.MyCommand.Path)

# Native stderr (for example a failed import probe) is turned into a
# terminating error when $ErrorActionPreference is Stop under Windows
# PowerShell 5.1. These helpers only need the exit code.
function Get-PythonMajorMinor {
    param([string]$CandidatePath)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        $output = & $CandidatePath -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
        if ($LASTEXITCODE -ne 0) { return $null }
        return ($output | Select-Object -First 1)
    } finally {
        $ErrorActionPreference = $previous
    }
}

function Test-KrigingImports {
    param([string]$PythonPath)
    $previous = $ErrorActionPreference
    $ErrorActionPreference = 'Continue'
    try {
        & $PythonPath -c "import pykrige, scipy" 2>$null
        return ($LASTEXITCODE -eq 0)
    } finally {
        $ErrorActionPreference = $previous
    }
}

# Candidate interpreters, most specific first.
$candidates = @(
    'D:\python\Python313\python.exe',
    'D:\python\Python\Python313\python.exe'
)
foreach ($name in @('python3.14', 'python3.13', 'python3.12', 'python3.11', 'python3.10')) {
    $cmd = Get-Command $name -ErrorAction SilentlyContinue
    if ($cmd) { $candidates += $cmd.Source }
}
# Last resort: whatever `python` resolves to. The version check below still
# requires 3.10+, so an old conda 3.9 is rejected.
$cmd = Get-Command python -ErrorAction SilentlyContinue
if ($cmd) { $candidates += $cmd.Source }

$python = $null
foreach ($candidate in $candidates) {
    if (-not (Test-Path -LiteralPath $candidate)) { continue }
    $version = Get-PythonMajorMinor $candidate
    if (-not $version) { continue }
    $parts = $version.Split('.')
    if ([int]$parts[0] -eq 3 -and [int]$parts[1] -ge 10) {
        $python = $candidate
        break
    }
}

if (-not $python) {
    Write-Host "[ERROR] No Python 3.10+ found. The project uses 'dict | None' annotations" -ForegroundColor Red
    Write-Host "        which fail on Python 3.9. Install 3.13 or pass a path manually:" -ForegroundColor Red
    Write-Host "        D:\python\Python313\python.exe -m uvicorn main:app --port $Port" -ForegroundColor Yellow
    exit 1
}

Write-Host "Using interpreter: $python" -ForegroundColor Green

# Kriging dependencies are optional to start, but required for the coverage
# estimate / confidence layers. Install them once if they are missing.
if (-not $SkipKrigingSetup) {
    if (Test-KrigingImports $python) {
        Write-Host "Kriging dependencies ready." -ForegroundColor Green
    } else {
        Write-Host "Kriging dependencies missing; installing PyKrige==1.7.3 and scipy==1.18.1..." -ForegroundColor Yellow
        $previous = $ErrorActionPreference
        $ErrorActionPreference = 'Continue'
        try {
            & $python -m pip install --disable-pip-version-check --no-input "PyKrige==1.7.3" "scipy==1.18.1"
        } finally {
            $ErrorActionPreference = $previous
        }
        if (Test-KrigingImports $python) {
            Write-Host "Kriging dependencies ready." -ForegroundColor Green
        } else {
            Write-Host "[WARN] Could not install/import the Kriging dependencies." -ForegroundColor Yellow
            Write-Host "       The backend will still start, but coverage estimate / confidence stay unavailable." -ForegroundColor Yellow
            Write-Host "       With network access, run:" -ForegroundColor Yellow
            Write-Host "         `"$python`" -m pip install PyKrige==1.7.3 scipy==1.18.1" -ForegroundColor Yellow
        }
    }
} else {
    Write-Host "Skipping Kriging dependency setup (-SkipKrigingSetup)." -ForegroundColor Yellow
}

Write-Host ("Starting uvicorn on http://{0}:{1}  (Ctrl+C to stop)" -f $HostAddress, $Port) -ForegroundColor Green
Write-Host ("Health check:  http://{0}:{1}/api/health" -f $HostAddress, $Port) -ForegroundColor Cyan
Write-Host ""

Push-Location $root
try {
    $uvicornArgs = @('-m', 'uvicorn', 'main:app', '--host', $HostAddress, '--port', $Port)
    if ($Reload) {
        # Watch only the project root so the 100MB CSV files are not scanned.
        $uvicornArgs += @('--reload', '--reload-dir', $root)
        Write-Host "Reload mode ON - backend restarts automatically on .py changes" -ForegroundColor Yellow
        Write-Host ""
    }
    & $python @uvicornArgs
} finally {
    Pop-Location
}
