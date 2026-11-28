$ErrorActionPreference = 'Stop'
$repoPath = (wsl.exe wslpath -u (Split-Path -Parent $PSScriptRoot)).Trim()
if ($LASTEXITCODE -ne 0) { throw 'WSL2 is required. Install Ubuntu in WSL2, then retry.' }
wsl.exe --cd $repoPath bash scripts/setup.sh
if ($LASTEXITCODE -ne 0) { throw 'Setup failed; see output above.' }
