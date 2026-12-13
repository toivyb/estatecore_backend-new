# Makes the two EstateCore scheduled tasks start again by themselves if they ever stop
# (not only at login): Windows checks every 5 minutes and starts a task that isn't running.
# Safe to run more than once. Writes what it did to logs\keep-running.txt
$root = Split-Path -Parent (Split-Path -Parent $PSScriptRoot)
$out = "$root\logs\keep-running.txt"
New-Item -ItemType Directory -Force -Path "$root\logs" | Out-Null
"=== $(Get-Date -Format s) ===" | Out-File $out
foreach ($name in 'EstateCore Backend', 'EstateCore App') {
  try {
    $t = Get-ScheduledTask -TaskName $name -ErrorAction Stop
    $logon = New-ScheduledTaskTrigger -AtLogOn -User $env:USERNAME
    $every = New-ScheduledTaskTrigger -Once -At (Get-Date).AddMinutes(1) -RepetitionInterval (New-TimeSpan -Minutes 5)
    $s = $t.Settings
    $s.MultipleInstances = 'IgnoreNew'          # already running = leave it alone
    $s.ExecutionTimeLimit = 'PT0S'              # never stop it for running too long
    $s.DisallowStartIfOnBatteries = $false
    $s.StopIfGoingOnBatteries = $false
    $s.StartWhenAvailable = $true
    Set-ScheduledTask -TaskName $name -Trigger $logon, $every -Settings $s -ErrorAction Stop | Out-Null
    "$name : OK (checks every 5 minutes, starts it if stopped)" | Out-File -Append $out
    if ((Get-ScheduledTask -TaskName $name).State -ne 'Running') {
      Start-ScheduledTask -TaskName $name
      "$name : was not running, started it" | Out-File -Append $out
    } else { "$name : running" | Out-File -Append $out }
  } catch {
    "$name : FAILED - $($_.Exception.Message)" | Out-File -Append $out
  }
}
"done" | Out-File -Append $out
