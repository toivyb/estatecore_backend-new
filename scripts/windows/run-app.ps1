# Serves the EstateCore web app on port 19006 (used by the "EstateCore App" scheduled task).
# It builds the web app from mobile\ , serves the finished build (no dev server), forwards /api to the backend,
# and rebuilds by itself whenever a file under mobile\ changes.
$ErrorActionPreference = "Continue"
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$mobile = "$root\mobile"
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
$log = "$root\logs\app.log"
Set-Location $mobile

function Build-Web {
  "[$(Get-Date -Format s)] building web app" | Out-File -Append -Encoding utf8 $log
  npm.cmd install --no-audit --no-fund *>> $log
  if (Test-Path "$mobile\dist-new") { Remove-Item -Recurse -Force "$mobile\dist-new" }
  npx.cmd expo export --platform web --output-dir dist-new *>> $log
  if (Test-Path "$mobile\dist-new\index.html") {
    if (Test-Path "$mobile\dist") { Remove-Item -Recurse -Force "$mobile\dist" }
    Rename-Item "$mobile\dist-new" "dist"
    "[$(Get-Date -Format s)] build ok" | Out-File -Append -Encoding utf8 $log
  } else { "[$(Get-Date -Format s)] BUILD FAILED, keeping the previous version" | Out-File -Append -Encoding utf8 $log }
}

function Newest-Source {
  Get-ChildItem $mobile -Recurse -File -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notmatch '\\(node_modules|dist|dist-new|\.expo)\\' -and $_.Extension -in '.js','.json','.png','.jpg','.ttf' } |
    Sort-Object LastWriteTime -Descending | Select-Object -First 1
}

function Start-Server {
  Start-Process -FilePath "node" -ArgumentList "`"$root\scripts\windows\serve-web.js`"" -PassThru -NoNewWindow `
    -RedirectStandardOutput "$root\logs\app-serve.log" -RedirectStandardError "$root\logs\app-serve.err.log"
}
$serverFile = "$root\scripts\windows\serve-web.js"

Build-Web
$built = Get-Date
$serverStamp = (Get-Item $serverFile).LastWriteTime
$server = Start-Server
while ($true) {
  Start-Sleep -Seconds 15
  if ($server.HasExited) { "[$(Get-Date -Format s)] web server stopped, exiting so the task restarts it" | Out-File -Append -Encoding utf8 $log; exit 1 }
  if ((Get-Item $serverFile).LastWriteTime -ne $serverStamp) {      # the web server itself was updated: restart it
    Start-Sleep -Seconds 3
    "[$(Get-Date -Format s)] web server updated, restarting it" | Out-File -Append -Encoding utf8 $log
    Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue
    Start-Sleep -Seconds 1
    $serverStamp = (Get-Item $serverFile).LastWriteTime
    $server = Start-Server
  }
  $n = Newest-Source
  if ($n -and $n.LastWriteTime -gt $built) { Start-Sleep -Seconds 5; $built = Get-Date; Build-Web }
}
