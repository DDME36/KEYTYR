@echo off
rem Builds handoff-bundle\KEYTYR.exe with the C# compiler that ships with Windows (.NET Framework 4), no downloads.
cd /d "%~dp0"
"%WINDIR%\Microsoft.NET\Framework64\v4.0.30319\csc.exe" /nologo /target:winexe /codepage:65001 /optimize+ ^
  /win32icon:keytyr.ico /r:System.Management.dll /r:System.Windows.Forms.dll /out:..\KEYTYR.exe KeytyrLauncher.cs
if errorlevel 1 (echo Build failed & exit /b 1)
echo Built ..\KEYTYR.exe
