@echo off
chcp 65001 >nul
cd /d "%~dp0"

if not exist "launchers\00_PROJET_C.ps1" (
    echo [ERREUR] launchers\00_PROJET_C.ps1 est introuvable.
    pause
    exit /b 1
)

powershell.exe -NoLogo -NoProfile -ExecutionPolicy Bypass -File "%~dp0launchers\00_PROJET_C.ps1" %*
if errorlevel 1 (
    echo.
    echo Le lanceur Projet C s'est termine avec une erreur.
    pause
)
