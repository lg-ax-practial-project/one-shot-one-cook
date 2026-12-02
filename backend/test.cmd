@echo off
cd /d "%~dp0"
docker compose -f compose.yaml exec -T api python -m pytest -q -p no:cacheprovider tests/test_contract.py
