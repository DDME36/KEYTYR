@echo off
set "PIANO_UNITY=C:\Program Files\Unity\Hub\Editor\6000.6.8f1\Editor\Unity.exe"
if not exist "%PIANO_UNITY%" (echo Unity Editor 6000.6.8f1 was not found. & pause & exit /b 1)
start "" "%PIANO_UNITY%" -projectPath "%~dp0..\UnityPreview"
