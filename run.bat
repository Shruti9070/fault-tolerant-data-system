@echo off
REM Fault-Tolerant Data Processing System - Quick Start Script

echo.
echo ========================================
echo Fault-Tolerant Data Processing System
echo ========================================
echo.

REM Check if Python is installed
python --version >nul 2>&1
if errorlevel 1 (
    echo ERROR: Python is not installed or not in PATH
    exit /b 1
)

REM Check if database exists
if not exist "data.db" (
    echo Initializing database...
    python init_db.py
    if errorlevel 1 (
        echo ERROR: Failed to initialize database
        exit /b 1
    )
) else (
    echo Database already exists
)

echo.
echo Starting server on http://localhost:5000
echo Press Ctrl+C to stop
echo.

python app.py
