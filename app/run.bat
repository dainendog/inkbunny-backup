@echo off
rem Shared launcher used by the numbered .bat files in the main folder.
rem It finds "uv" (the small program that runs the tool), offers to install it if it is
rem missing, and then starts IB-Backup.py with the action it was given.
title IB-Backup
chcp 65001 >nul
cd /d "%~dp0.."

set "UV=uv"
where uv >nul 2>nul && goto run
set "UV=%USERPROFILE%\.local\bin\uv.exe"
if exist "%UV%" goto run

echo.
echo This tool needs a small free program called "uv" to run, and it is not installed yet.
echo You only need to install it once. (If you use IB-Replace, it is the same one.)
echo It is downloaded from its official site, astral.sh.
echo.
choice /c YN /m "Install uv now"
if errorlevel 2 goto nouv
powershell -NoProfile -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
if exist "%UV%" goto run

:nouv
echo.
echo uv is not installed, so the tool can't start.
echo You can install it later from https://docs.astral.sh/uv/ and run this again.
echo.
pause
exit /b

:run
echo Starting... (the very first time this can take a minute)
echo.
"%UV%" run --quiet "app\IB-Backup.py" %*
echo.
pause
