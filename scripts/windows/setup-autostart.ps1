# One-time setup. Run in a normal (non-admin) PowerShell:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\setup-autostart.ps1
# Creates .env (secrets stay on this PC), runs migrations, and registers two hidden
# scheduled tasks that start at every login and restart if they stop.
$ErrorActionPreference = "Stop"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location $root

if (-not (Test-Path "$root\.env")) {
  $k1 = python -c "import secrets;print(secrets.token_hex(32))"
  $k2 = python -c "import secrets;print(secrets.token_hex(32))"
  $site = Read-Host "Web address people will use for the app (e.g. https://app.yourcompany.com; Enter = this PC only)"
  $origins = "http://localhost:19006,http://127.0.0.1:19006"
  if ($site -match '^https?://[A-Za-z0-9.\-]+(:[0-9]+)?/?$') { $origins = $site.TrimEnd('/') + "," + $origins }
  # Production mode: production web server, real error handling, background jobs; browsers may call the API only from
  # your own app; the API itself only answers this computer (the app server and the tunnel forward to it).
  @"
FLASK_ENV=production
SECRET_KEY=$k1
JWT_SECRET_KEY=$k2
DATABASE_URL=sqlite:///estatecore.db
CORS_ORIGINS=$origins
ALLOW_MEMORY_RATE_LIMITS=1
BACKEND_HOST=127.0.0.1
"@ | Set-Content -Encoding ascii "$root\.env"
  Write-Host "Created .env (production mode)"
}

# Migrations + first admin (only asks if you want to create/reset one)
Get-Content "$root\.env" | ForEach-Object {
  if ($_ -match '^\s*([^#=\s]+)\s*=\s*(.*)\s*$') { [Environment]::SetEnvironmentVariable($matches[1], $matches[2], "Process") }
}
python -m flask --app wsgi db upgrade
$email = Read-Host "Admin email (leave blank to skip creating/resetting an admin)"
if ($email) {
  $sec = Read-Host "Password (12+ characters)" -AsSecureString
  $pw = [Runtime.InteropServices.Marshal]::PtrToStringAuto([Runtime.InteropServices.Marshal]::SecureStringToBSTR($sec))
  $env:SEED_ADMIN_EMAIL = $email; $env:SEED_ADMIN_PASSWORD = $pw
  python scripts/create_super_admin.py
  Remove-Item Env:SEED_ADMIN_PASSWORD
}

function Register-EC($name, $script) {
  $action = New-ScheduledTaskAction -Execute "powershell.exe" `
    -Argument "-WindowStyle Hidden -NoProfile -ExecutionPolicy Bypass -File `"$root\scripts\windows\$script`"" -WorkingDirectory $root
  $trigger = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
  $settings = New-ScheduledTaskSettingsSet -AllowStartIfOnBatteries -DontStopIfGoingOnBatteries `
    -RestartCount 99 -RestartInterval (New-TimeSpan -Minutes 1) -ExecutionTimeLimit ([TimeSpan]::Zero) -StartWhenAvailable
  Register-ScheduledTask -TaskName $name -Action $action -Trigger $trigger -Settings $settings -Force | Out-Null
  Start-ScheduledTask -TaskName $name
  Write-Host "Registered and started: $name"
}
Register-EC "EstateCore Backend" "run-backend.ps1"
Register-EC "EstateCore App" "run-app.ps1"
# Also check every 5 minutes and start them again if they ever stopped (not only at login)
& "$root\scripts\windows\keep-running.ps1"

Write-Host ""
Write-Host "Done. Open http://localhost:19006 in a minute (first start installs packages)."
Write-Host "Logs: $root\logs\backend.log and app.log"
Write-Host "Stop/remove:  Unregister-ScheduledTask -TaskName 'EstateCore Backend','EstateCore App' -Confirm:`$false"
