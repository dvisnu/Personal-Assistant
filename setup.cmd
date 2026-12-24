@echo off
rem Double-click this once to install Argus. Safe to run again: it only does what is still missing.
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\setup.ps1" %*
echo.
pause
