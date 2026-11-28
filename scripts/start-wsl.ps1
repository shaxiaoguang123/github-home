$ErrorActionPreference = 'Stop'
$repoPath = (wsl.exe wslpath -u (Split-Path -Parent $PSScriptRoot)).Trim()
wsl.exe --cd $repoPath bash scripts/start.sh
exit $LASTEXITCODE
