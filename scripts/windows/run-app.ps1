# Starts the EstateCore web app (Expo) on port 19006. Used by the "EstateCore App" scheduled task.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
Set-Location "$root\mobile"
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$log = "$root\logs\app.log"
npm.cmd install --no-audit --no-fund *>> $log
npx.cmd expo start --web --port 19006 *>> $log
