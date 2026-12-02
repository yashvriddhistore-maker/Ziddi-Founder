@echo off
title OM SHREE Studio — Local Fast Bulk Server (Port 8080)
cd /d "%~dp0"
echo Starting OM SHREE Local Fast Bulk Server at http://127.0.0.1:8080 ...
start "" http://127.0.0.1:8080
python app.py
pause
