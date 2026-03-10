@echo off
setlocal
title ADB Phone Controller - Setup

echo Checking for Python...
python --version >nul 2>&1
if %errorlevel% neq 0 (
    echo [ERROR] Python is not installed or not in PATH.
    echo Please install Python 3.10+ from https://www.python.org/
    pause
    exit /b 1
)

echo Creating Virtual Environment (venv)...
python -m venv venv

echo Activating Virtual Environment and Installing Dependencies...
call venv\Scripts\activate
python -m pip install --upgrade pip
pip install -r requirements.txt

if %errorlevel% neq 0 (
    echo [ERROR] Installation failed.
    pause
    exit /b 1
)

echo.
echo [SUCCESS] Environment setup complete!
echo You can now run the app using 'run.bat'.
echo.
pause
