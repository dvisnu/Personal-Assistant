# Starts Argus: Hermes (if it isn't running yet) and the web page. Run it through start.cmd.
# Closing the window stops what this window started. Plain ASCII: Windows PowerShell 5.1 reads this file.
param([switch]$NoBrowser)
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$python = Join-Path $repo '.venv\Scripts\python.exe'
$works = $false
if (Test-Path $python) { & $python -c 'pass'; $works = $LASTEXITCODE -eq 0 }
if (-not $works) { Write-Host 'Argus is not set up yet (or its Python has moved): run setup.cmd first.' -ForegroundColor Red; exit 1 }
$startArgs = @(if ($NoBrowser) { '--no-browser' })
& $python (Join-Path $repo 'scripts\start.py') @startArgs
exit $LASTEXITCODE
