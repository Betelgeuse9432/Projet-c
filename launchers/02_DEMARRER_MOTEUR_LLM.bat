@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
python -m llm_work --config config\llm_work.json run
pause
