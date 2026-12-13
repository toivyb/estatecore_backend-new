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
# Auto-restart: whenever a .py / requirements / migration file changes, stop the API,
# reinstall + upgrade the database, and start it again (checked every 5 seconds).
function Get-CodeStamp {
  $files = Get-ChildItem -Path $root -Recurse -File -Include *.py,requirements.txt -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\(node_modules|logs|\.git|mobile|__pycache__|venv|\.venv)\\' }
  ($files | ForEach-Object { "$($_.FullName)|$($_.LastWriteTimeUtc.Ticks)|$($_.Length)" } | Sort-Object) -join ";"
}

while ($true) {
  $stamp = Get-CodeStamp
  "[$(Get-Date -Format s)] starting backend" | Out-File -Append $log
  python -m pip install --user -q -r requirements.txt *>> $log
  python -m flask --app wsgi db upgrade *>> $log
  $proc = Start-Process -FilePath python -ArgumentList "run.py" -WorkingDirectory $root -NoNewWindow -PassThru -RedirectStandardOutput "$root\logs\backend.out.log" -RedirectStandardError "$root\logs\backend.err.log"
  while (-not $proc.HasExited) {
    Start-Sleep -Seconds 5
    if ((Get-CodeStamp) -ne $stamp) {
      Start-Sleep -Seconds 3   # let a multi-file update finish
      "[$(Get-Date -Format s)] code changed, restarting" | Out-File -Append $log
      Stop-Process -Id $proc.Id -Force -ErrorAction SilentlyContinue
      break
    }
  }
  if ($proc.HasExited) { "[$(Get-Date -Format s)] backend exited ($($proc.ExitCode)), restarting in 5s" | Out-File -Append $log; Start-Sleep -Seconds 5 }
}
