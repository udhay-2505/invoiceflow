@echo off
rem Generate business alerts for every workspace (Phase 17D).
rem Scheduled every 6 hours by Windows Task Scheduler: task "InvoiceFlow\Generate alerts".
rem Paths are relative to this file: backend\scripts\ -> backend\, venv at the repo root.
cd /d "%~dp0.."
if not exist logs mkdir logs
echo [%date% %time%] generate_alerts >> logs\generate_alerts.log
"..\venv\Scripts\python.exe" manage.py generate_alerts >> logs\generate_alerts.log 2>&1
echo [%date% %time%] exit %errorlevel% >> logs\generate_alerts.log
