@echo off
rem Starts KEYTYR local web server and opens the 3D app. Keep this window open while you use the page; close it to stop.
cd /d "%~dp0"
if exist "..\.venv-audio\Scripts\python.exe" (
  "..\.venv-audio\Scripts\python.exe" serve-viewer.py %*
) else (
  where python >nul 2>nul || (echo Python was not found. Install Python from python.org first. & pause & exit /b 1)
  python serve-viewer.py %*
)
if errorlevel 1 pause
