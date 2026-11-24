@echo off
rem Runs every check of the new code. Needs Node.js; the C# check uses the .NET that comes with Unity.
cd /d "%~dp0"
node finger-sim\solver.test.js || goto :fail
node piano-hands\tests.js || goto :fail
python natural_fingers.py || goto :fail
set DOTNET=C:\Program Files\Unity\Hub\Editor\6000.6.8f1\Editor\Data\DotNetSdk\dotnet.exe
"%DOTNET%" run --project UnityFingers\Tests\Tests.csproj || goto :fail
echo ALL OK
exit /b 0
:fail
echo FAILED
exit /b 1
