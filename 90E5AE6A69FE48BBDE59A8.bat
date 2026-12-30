@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\DDOWN.exe" (
    start "" "dist\DDOWN.exe"
) else (
    start "" pythonw "app.py"
)
