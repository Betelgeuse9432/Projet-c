@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
python -m project_runtime --project project.json init
pause
