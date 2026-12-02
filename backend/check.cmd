@echo off
cd /d "%~dp0"
if /i "%~1"=="inputs" (
    docker compose -f compose.yaml exec -T api python -m tests.inputs
    exit /b
)
if "%~1"=="" (
    docker compose -f compose.yaml exec -T api python -m tests.smoke
) else (
    docker compose -f compose.yaml exec -T api python -m tests.smoke - < "%~f1"
)
