@echo off
rem Double-click: restarts the EstateCore web app (and its web server). Report: logs\restart-app.txt
cd /d "%~dp0\..\.."
if not exist logs mkdir logs
set OUT=logs\restart-app.txt
echo === %date% %time% === > %OUT%
schtasks /end /tn "EstateCore App" >> %OUT% 2>&1
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":19006 " ^| findstr LISTENING') do taskkill /f /pid %%p >> %OUT% 2>&1
timeout /t 3 /nobreak >nul
schtasks /run /tn "EstateCore App" >> %OUT% 2>&1
timeout /t 60 /nobreak >nul
echo --- app server >> %OUT%
curl.exe -s -m 10 http://127.0.0.1:19006/api/health >> %OUT% 2>&1
echo. >> %OUT%
echo done >> %OUT%
