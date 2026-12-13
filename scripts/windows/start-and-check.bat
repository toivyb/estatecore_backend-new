@echo off
rem Starts the EstateCore backend + app tasks and writes a status report to logs\check.txt
cd /d "%~dp0\..\.."
if not exist logs mkdir logs
set OUT=logs\check.txt
echo === %date% %time% === > %OUT%
echo --- tasks before >> %OUT%
schtasks /query /tn "EstateCore Backend" /fo list 2>&1 | findstr /i "TaskName Status" >> %OUT%
schtasks /query /tn "EstateCore App" /fo list 2>&1 | findstr /i "TaskName Status" >> %OUT%
echo --- starting backend task >> %OUT%
schtasks /run /tn "EstateCore Backend" >> %OUT% 2>&1
timeout /t 30 /nobreak >nul
echo --- port 5000 >> %OUT%
netstat -ano | findstr ":5000 " >> %OUT%
echo --- port 19006 >> %OUT%
netstat -ano | findstr ":19006 " >> %OUT%
echo --- backend health >> %OUT%
curl.exe -s -m 10 http://127.0.0.1:5000/health >> %OUT% 2>&1
echo. >> %OUT%
echo --- through app server >> %OUT%
curl.exe -s -m 10 http://127.0.0.1:19006/api/health >> %OUT% 2>&1
echo. >> %OUT%
echo --- tasks after >> %OUT%
schtasks /query /tn "EstateCore Backend" /fo list 2>&1 | findstr /i "TaskName Status" >> %OUT%
echo --- last backend errors >> %OUT%
powershell -NoProfile -Command "Get-Content logs\backend.err.log -Tail 15" >> %OUT% 2>&1
echo done >> %OUT%
