@echo off
rem Makes the login you type a platform admin (sees every customer) and restarts the backend.
cd /d "%~dp0\..\.."
set /p ADMIN_LOGIN=Type the login email to make platform admin, then press Enter: 
if "%ADMIN_LOGIN%"=="" exit /b 1
set OUT=logs\admin-check.txt
echo === %date% %time% === > %OUT%
findstr /b /c:"PLATFORM_ADMIN_EMAILS=" .env >nul 2>&1
if errorlevel 1 (
  echo.>> .env
  echo PLATFORM_ADMIN_EMAILS=%ADMIN_LOGIN%>> .env
  echo added PLATFORM_ADMIN_EMAILS to .env >> %OUT%
) else (
  echo PLATFORM_ADMIN_EMAILS already in .env - edit that line by hand to add another login >> %OUT%
)
schtasks /end /tn "EstateCore Backend" >> %OUT% 2>&1
timeout /t 5 /nobreak >nul
for /f "tokens=5" %%p in ('netstat -ano ^| findstr ":5000 " ^| findstr LISTENING') do taskkill /f /pid %%p >> %OUT% 2>&1
timeout /t 3 /nobreak >nul
schtasks /run /tn "EstateCore Backend" >> %OUT% 2>&1
timeout /t 30 /nobreak >nul
curl.exe -s -m 10 http://127.0.0.1:5000/health >> %OUT% 2>&1
echo. >> %OUT%
powershell -NoProfile -Command "Get-Content logs\backend.err.log | Select-String -Pattern 'Promoted' | Select-Object -Last 5" >> %OUT% 2>&1
echo done >> %OUT%
echo Finished. Log in again on your phone.
pause
