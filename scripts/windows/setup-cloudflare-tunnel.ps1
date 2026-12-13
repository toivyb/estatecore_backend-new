# One-time setup: publishes the EstateCore web app at https://app.estatecorehq.com through a Cloudflare Tunnel.
# No router ports are opened. Run in PowerShell AS ADMINISTRATOR:
#   powershell -ExecutionPolicy Bypass -File scripts\windows\setup-cloudflare-tunnel.ps1
param(
  [string]$Hostname = "app.estatecorehq.com",
  [string]$TunnelName = "estatecore",
  [int]$Port = 19006
)
$ErrorActionPreference = "Stop"

# 1. install cloudflared if missing
if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) {
  Write-Host "Installing cloudflared..."
  winget install --id Cloudflare.cloudflared -e --accept-source-agreements --accept-package-agreements
  $env:Path = [System.Environment]::GetEnvironmentVariable("Path","Machine") + ";" + [System.Environment]::GetEnvironmentVariable("Path","User")
  if (-not (Get-Command cloudflared -ErrorAction SilentlyContinue)) { throw "cloudflared installed but not found. Close this window, open a new Administrator PowerShell and run this script again." }
}

# 2. sign in to Cloudflare (opens a browser; choose estatecorehq.com)
$cert = Join-Path $env:USERPROFILE ".cloudflared\cert.pem"
if (-not (Test-Path $cert)) { Write-Host "A browser opens: log in to Cloudflare and pick estatecorehq.com"; cloudflared tunnel login }

# 3. create the tunnel (skipped if it exists) and point the hostname at it
$exists = (cloudflared tunnel list 2>$null) -match "\b$TunnelName\b"
if (-not $exists) { cloudflared tunnel create $TunnelName }
cloudflared tunnel route dns --overwrite-dns $TunnelName $Hostname
$id = ((cloudflared tunnel list -o json | ConvertFrom-Json) | Where-Object { $_.name -eq $TunnelName }).id
$cred = Join-Path $env:USERPROFILE ".cloudflared\$id.json"

# 4. config: only the app port is published; /api is forwarded to the backend by the app server
$dir = "C:\ProgramData\cloudflared"
New-Item -ItemType Directory -Force -Path $dir | Out-Null
Copy-Item $cred "$dir\$id.json" -Force
@"
tunnel: $id
credentials-file: $dir\$id.json
ingress:
  - hostname: $Hostname
    service: http://127.0.0.1:$Port
  - service: http_status:404
"@ | Set-Content -Encoding ascii "$dir\config.yml"

# 5. run as a Windows service that starts with the PC
cloudflared --config "$dir\config.yml" service install
Start-Service cloudflared -ErrorAction SilentlyContinue
Write-Host ""
Write-Host "Done. Open https://$Hostname on your phone (give it a minute for DNS)."
