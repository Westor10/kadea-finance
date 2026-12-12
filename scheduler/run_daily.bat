@echo off
REM Lancement quotidien du pipeline Kadea Finance (Planificateur de tâches Windows).
REM Création de la tâche (une seule fois, dans une invite de commandes) :
REM   schtasks /Create /TN "KadeaFinance" /TR "\"%~dp0run_daily.bat\"" /SC DAILY /ST 05:45
cd /d "%~dp0.."
python run_pipeline.py >> data\scheduler.log 2>&1
exit /b %ERRORLEVEL%
