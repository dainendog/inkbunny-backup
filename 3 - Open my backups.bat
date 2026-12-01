@echo off
cd /d "%~dp0"
if exist "Backups\" (
    start "" "Backups"
) else (
    echo There are no backups yet. Double-click "1 - Back up.bat" first.
    echo.
    pause
)
