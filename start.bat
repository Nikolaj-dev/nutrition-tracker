@echo off
rem AnemoBook locally without Docker. Add --rebuild after start.bat to rebuild the frontend.
cd /d "%~dp0"
if /i "%~1"=="--rebuild" (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\local.ps1" start -Rebuild
) else (
    powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\local.ps1" start
)
pause
