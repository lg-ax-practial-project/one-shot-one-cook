@echo off
cd /d "%~dp0"
docker compose -f compose.yaml up --build -d --wait
if errorlevel 1 exit /b 1
echo Local API is ready. Run check.cmd
