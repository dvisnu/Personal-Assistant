# One-time setup on Windows. Run it through setup.cmd. Plain ASCII: Windows PowerShell 5.1 reads this file.
#   1. installs Hermes Agent with its official installer, if it is missing (asks first)
#   2. makes our own Python environment (.venv)
#   3. hands over to scripts/setup.py: keys, models, agents, web page
# Hermes brings its own Python and Node.js, so nothing else has to be installed first.
$ErrorActionPreference = 'Stop'
$repo = Split-Path -Parent $PSScriptRoot
$hermesHome = if ($env:HERMES_HOME) { $env:HERMES_HOME } else { Join-Path $env:LOCALAPPDATA 'hermes' }
# The Hermes version Argus was built and tested with (v0.23.6). A newer one may work, but nobody checked.
$hermesCommit = 'a6d60eda2aa6d0bf59189a79647ca8e35600a141'

function Find-Hermes {
    $cmd = Get-Command hermes.exe -ErrorAction SilentlyContinue
    if ($cmd) { return $cmd.Source }
    foreach ($dir in @($hermesHome, (Join-Path $env:LOCALAPPDATA 'hermes'))) {
        $exe = Join-Path $dir 'bin\hermes.exe'
        if (Test-Path $exe) { return $exe }
    }
}

function Find-Python {
    # Your own Python first: Hermes replaces its copy when it updates, which would break .venv.
    foreach ($name in 'py.exe', 'python.exe') {
        $cmd = Get-Command $name -ErrorAction SilentlyContinue
        # Windows ships a fake python.exe that only opens the Store
        if (-not $cmd -or $cmd.Source -like '*\WindowsApps\*') { continue }
        $found = & $cmd.Source -c "import sys; print(sys.executable if sys.version_info >= (3, 11) else '')"
        if ($LASTEXITCODE -eq 0 -and $found) { return $found }
    }
    foreach ($dir in @($hermesHome, (Join-Path $env:LOCALAPPDATA 'hermes'))) {
        $own = Get-ChildItem (Join-Path $dir 'tools\python-3*\python.exe') -ErrorAction SilentlyContinue | Select-Object -Last 1
        if ($own) { return $own.FullName }
    }
}

try {
    Write-Host "`n  Argus setup`n" -ForegroundColor Cyan
    $setupArgs = @($args)

    if (-not (Find-Hermes)) {
        Write-Host 'Argus runs on Hermes Agent, a free program by Nous Research. It is not on this PC yet.'
        Write-Host 'Installing it downloads a few GB and can take 10 minutes or more.'
        if ((Read-Host 'Install Hermes Agent now? [Y/n]') -match '^\s*n') { throw 'Argus needs Hermes Agent. Run setup.cmd again when you want to install it.' }
        [Net.ServicePointManager]::SecurityProtocol = [Net.SecurityProtocolType]::Tls12
        $installer = Join-Path $env:TEMP 'hermes-install.ps1'
        Invoke-WebRequest 'https://hermes-agent.nousresearch.com/install.ps1' -OutFile $installer -UseBasicParsing
        & powershell.exe -NoProfile -ExecutionPolicy Bypass -File $installer -NonInteractive -Commit $hermesCommit
        $failed = $LASTEXITCODE
        Remove-Item $installer -ErrorAction SilentlyContinue
        if ($failed -or -not (Find-Hermes)) { throw 'The Hermes installer did not finish. Its messages are above. Run setup.cmd again to retry.' }
        $setupArgs += '--fresh'
    }
    $env:PATH = (Split-Path -Parent (Find-Hermes)) + ';' + $env:PATH

    $venvPython = Join-Path $repo '.venv\Scripts\python.exe'
    $works = $false
    if (Test-Path $venvPython) { & $venvPython -c 'pass'; $works = $LASTEXITCODE -eq 0 }
    if (-not $works) {
        $python = Find-Python
        if (-not $python) { throw 'No Python 3.11 or newer found. Install it from https://www.python.org/downloads/ and run setup.cmd again.' }
        Write-Host 'Making the Python environment...'
        & $python -m venv --clear (Join-Path $repo '.venv')
        if ($LASTEXITCODE) { throw 'Could not make the Python environment (.venv).' }
    }
    & $venvPython -m pip install --quiet --disable-pip-version-check -r (Join-Path $repo 'web\requirements.txt')
    if ($LASTEXITCODE) { throw 'Could not install the Python packages. Check your internet connection.' }

    & $venvPython (Join-Path $repo 'scripts\setup.py') @setupArgs
    exit $LASTEXITCODE
} catch {
    Write-Host "`nSetup stopped: $($_.Exception.Message)" -ForegroundColor Red
    exit 1
}
