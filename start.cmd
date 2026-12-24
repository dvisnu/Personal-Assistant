@echo off
rem Double-click this to use Argus. Keep the window open while you use it.
title Argus
powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%~dp0scripts\start.ps1" %*
if errorlevel 1 pause
