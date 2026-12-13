# Starts the EstateCore API. Used by the "EstateCore Backend" scheduled task.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$log = "$root\logs\backend.log"

# Load .env into this process (KEY=VALUE lines)
Get-Content "$root\.env" | ForEach-Object {
  if ($_ -match '^\s*([^#=\s]+)\s*=\s*(.*)\s*$') { [Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process") }
}

# Runs entirely from this folder. GitHub is only contacted if you add AUTO_UPDATE=1 to .env.
if ($env:AUTO_UPDATE -eq "1") { git pull --ff-only *>> $log }
python -m pip install --user -q -r requirements.txt *>> $log
python -m flask --app wsgi db upgrade *>> $log
python run.py *>> $log
