#Requires -Version 5.1
<#
.SYNOPSIS
  One-command Windows bootstrap for dot-omni (zero required dependencies, Python 3.11+).
#>
$ErrorActionPreference = "Stop"
Write-Host "=== dot-omni Windows Installer ===" -ForegroundColor Cyan

$py = Get-Command python -ErrorAction SilentlyContinue
if (-not $py) {
  Write-Error "Python 3.11+ is required. Install from https://www.python.org/downloads/ and re-run."
  exit 1
}

$verCheck = & python -c "import sys; print(f'{sys.version_info.major}.{sys.version_info.minor}'); sys.exit(0 if sys.version_info >= (3,11) else 1)"
if ($LASTEXITCODE -ne 0) {
  Write-Error "Python 3.11+ is required (found $verCheck)."
  exit 1
}
Write-Host "Python $verCheck detected." -ForegroundColor Green

$repoDir = Split-Path -Parent $MyInvocation.MyCommand.Path
Set-Location $repoDir

Write-Host "Installing dot-omni CLI command (editable, zero external packages)..." -ForegroundColor Yellow
& python -m pip install --no-deps --no-build-isolation -e . 2>$null
if ($LASTEXITCODE -ne 0) {
  Write-Host "pip editable install skipped; you can always run: python -m dot_omni" -ForegroundColor DarkYellow
}

Write-Host "Launching interactive setup wizard..." -ForegroundColor Cyan
& python -B -X utf8 -m dot_omni setup
