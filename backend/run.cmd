@echo off
cd /d "%~dp0"
if not exist .env if "%DEMO_TOKEN_01%"=="" if "%DEMO_TOKEN_02%"=="" (
    powershell -NoProfile -Command "$settings = @('APP_ENV=local', ('DEMO_TOKEN_01=' + [guid]::NewGuid().ToString('N')), ('DEMO_TOKEN_02=' + [guid]::NewGuid().ToString('N'))); Set-Content -LiteralPath '.env' -Value $settings -Encoding Ascii"
    if errorlevel 1 exit /b 1
)
docker compose -f compose.yaml up --build -d --wait
if errorlevel 1 exit /b 1
echo Local API is ready. Run check.cmd
