@echo off
title Mabinogi G22 localization patcher
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0Install-Localization.ps1" %*
if errorlevel 1 (echo. & echo The patch did not complete. Nothing in your original folders was changed. & pause)
