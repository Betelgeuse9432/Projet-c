@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
python -m chat_cli --project project.json
pause
