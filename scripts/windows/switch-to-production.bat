@echo off
rem Double-click: switches EstateCore on this computer to production mode and restarts it. Report: logs\production.txt
cd /d "%~dp0\..\.."
if not exist logs mkdir logs
set OUT=logs\production.txt
echo === %date% %time% === > %OUT%
python -m pip install --user -q waitress >> %OUT% 2>&1
python scripts\windows\switch_to_production.py %* >> %OUT% 2>&1
if errorlevel 1 goto end
schtasks /end /tn "EstateCore Backend" >> %OUT% 2>&1
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5000 " ^| findstr LISTENING') do taskkill /f /pid %%p >> %OUT% 2>&1
timeout /t 3 /nobreak >nul
schtasks /run /tn "EstateCore Backend" >> %OUT% 2>&1
timeout /t 45 /nobreak >nul
echo --- backend health >> %OUT%
curl.exe -s -m 10 http://127.0.0.1:5000/health >> %OUT% 2>&1
echo. >> %OUT%
echo --- through the app server >> %OUT%
curl.exe -s -m 10 http://127.0.0.1:19006/api/health >> %OUT% 2>&1
echo. >> %OUT%
echo --- last backend lines >> %OUT%
powershell -NoProfile -Command "Get-Content logs\backend.err.log -Tail 8" >> %OUT% 2>&1
:end
echo done >> %OUT%
