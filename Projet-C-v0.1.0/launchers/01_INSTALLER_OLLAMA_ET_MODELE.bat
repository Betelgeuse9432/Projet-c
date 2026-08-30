@echo off
chcp 65001 >nul
cd /d "%~dp0\.."
where ollama >nul 2>&1
if errorlevel 1 (
  echo Ollama n'est pas installe ou n'est pas dans PATH.
  echo Telecharge-le depuis https://ollama.com/download/windows
  start "" "https://ollama.com/download/windows"
  pause
  exit /b 1
)
echo Telechargement ou verification de qwen3:8b...
ollama pull qwen3:8b
if errorlevel 1 (
  echo Echec du telechargement du modele.
  pause
  exit /b 1
)
python -m llm_work --config config\llm_work.json check
if errorlevel 1 (
  echo Ollama repond, mais la verification Projet C a echoue.
  pause
  exit /b 1
)
echo Ollama et le modele sont prets pour Projet C.
pause
