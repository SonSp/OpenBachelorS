@echo off
cd /d "%~dp0"
py -3.12 -m pipx run poetry run uvicorn --port 8443 --reload openbachelors.app:app
pause
