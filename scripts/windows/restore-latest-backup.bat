@echo off
rem Double-click: checks the newest backup and puts it back over the live data (asks for the backup password).
rem The app is stopped first and started again after. Your current data is kept as *.before-restore-<time>.
cd /d "%~dp0\..\.."
echo This replaces the live database and files with the newest backup.
set /p OK=Type YES to continue: 
if /i not "%OK%"=="YES" exit /b
schtasks /end /tn "EstateCore Backend"
timeout /t 5 /nobreak >nul
python scripts\restore_backup.py latest --apply
schtasks /run /tn "EstateCore Backend"
pause
