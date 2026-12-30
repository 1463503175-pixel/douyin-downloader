@echo off
chcp 65001 >nul
cd /d "%~dp0"
if exist "dist\抖音下载器.exe" (
    start "" "dist\抖音下载器.exe"
) else (
    start "" pythonw "app.py"
)
