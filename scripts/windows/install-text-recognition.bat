@echo off
rem Double-click: installs free text recognition (Tesseract) so photographed and scanned building bills can be read.
rem Uses Windows' own installer (winget). Report: logs\install-text-recognition.txt
cd /d "%~dp0\..\.."
if not exist logs mkdir logs
set OUT=logs\install-text-recognition.txt
echo === %date% %time% === > %OUT%
where winget >> %OUT% 2>&1 || (echo winget is missing: install "App Installer" from the Microsoft Store, then run this again. >> %OUT% & goto :check)
winget install -e --id UB-Mannheim.TesseractOCR --silent --accept-source-agreements --accept-package-agreements >> %OUT% 2>&1
:check
echo --- installed copy >> %OUT%
if exist "%ProgramFiles%\Tesseract-OCR\tesseract.exe" ("%ProgramFiles%\Tesseract-OCR\tesseract.exe" --version >> %OUT% 2>&1) else if exist "%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe" ("%LOCALAPPDATA%\Programs\Tesseract-OCR\tesseract.exe" --version >> %OUT% 2>&1) else (echo not found >> %OUT%)
echo done >> %OUT%
