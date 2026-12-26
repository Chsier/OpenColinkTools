@echo off
setlocal
title PlanList Preview

set "LAUNCHER=%~dp0open-planlist.ps1"
if not exist "%LAUNCHER%" (
  echo [ERROR] Missing launcher: %LAUNCHER%
  pause
  exit /b 1
)

if "%~1"=="" (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%LAUNCHER%"
) else (
  powershell.exe -NoProfile -ExecutionPolicy Bypass -File "%LAUNCHER%" -Workspace "%~1"
)

if errorlevel 1 (
  echo.
  echo PlanList failed to start.
  pause
  exit /b 1
)

endlocal
