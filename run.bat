@echo off
title ADB Phone Controller
echo Starting ADB Phone Controller...
cd /d "%~dp0"
call venv\Scripts\activate
python main.py
pause
