@echo off
rem Stops the local AnemoBook backend and its PostgreSQL.
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\local.ps1" stop
