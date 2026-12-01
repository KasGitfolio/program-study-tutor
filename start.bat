@echo off
rem Program Study Tutor launcher: double-click this file (or run it from any folder).
rem First run: creates the .venv folder and installs the requirements. Every run: starts the app and opens it.
setlocal
cd /d "%~dp0"
if not exist "aitutor\__main__.py" (
    echo This file must stay in the Program Study Tutor folder, next to the "aitutor" folder.
    pause
    exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
    echo First run: creating the Python environment in "%cd%\.venv" ...
    py -3 -m venv .venv 2>nul || python -m venv .venv
    if not exist ".venv\Scripts\python.exe" (
        echo.
        echo Could not create the environment. Install Python 3.11 or newer from https://www.python.org/downloads/
        echo and tick "Add python.exe to PATH" in the installer, then run this file again.
        pause
        exit /b 1
    )
)

echo Checking the required packages ...
".venv\Scripts\python.exe" -m pip install --disable-pip-version-check -q -r requirements.txt
if errorlevel 1 (
    echo.
    echo Installing the required packages failed. Check your internet connection and run this file again.
    echo If the error mentions a path that is too long, move this folder somewhere short, e.g. C:\StudyTutor,
    echo delete its .venv folder and run this file again.
    pause
    exit /b 1
)

if "%AITUTOR_PORT%"=="" (set "PORT=8765") else (set "PORT=%AITUTOR_PORT%")
if not defined AITUTOR_NO_BROWSER start "" /b cmd /c "timeout /t 4 /nobreak >nul & start "" http://127.0.0.1:%PORT%"
echo.
echo Program Study Tutor is starting at http://127.0.0.1:%PORT%
echo Keep this window open while you use the app. Close it (or press Ctrl+C) to stop the app.
echo.
".venv\Scripts\python.exe" -m aitutor
pause
