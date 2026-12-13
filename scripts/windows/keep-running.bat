@echo off
rem Double-click: makes the EstateCore tasks restart themselves if they stop. Report: logs\keep-running.txt
cd /d "%~dp0\..\.."
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0keep-running.ps1"
