@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -m abbas %*
) else (
    echo Run setup.ps1 first:  powershell -ExecutionPolicy Bypass -File .\setup.ps1
    exit /b 1
)
