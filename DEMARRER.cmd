@echo off
setlocal
cd /d "%~dp0"
set "PLAYWRIGHT_BROWSERS_PATH=%CD%\.browsers"
set "TESTPILOT_DATA=%CD%\.testpilot"
set "TESTPILOT_PORT=8080"
set "TESTPILOT_DEMO_PORT=8081"
set "TESTPILOT_STAGING_ORIGINS="
set "TESTPILOT_ISOLATED_ORIGINS="
set "TESTPILOT_EMAIL_ALERTS=0"
echo TestPilot AI - http://127.0.0.1:8080/
echo Garder cette fenetre ouverte. Ctrl+C pour arreter.
"runtime\python.exe" -m testpilot.ui
if errorlevel 1 pause
