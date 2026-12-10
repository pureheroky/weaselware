@echo off
setlocal
where py >nul 2>nul
if errorlevel 1 (
    echo Python 3.13 from python.org is required. Install it with:
    echo winget install --id Python.Python.3.13 -e --source winget
    echo Then reopen your terminal and try again.
    pause
    exit /b 1
)
py -V:PythonCore/3.13 "%~dp0launch_windows.py" %*
set "WEASELWARE_EXIT=%ERRORLEVEL%"
if not "%WEASELWARE_EXIT%"=="0" (
    echo.
    echo Weaselware could not start. Check the message above.
    pause
)
exit /b %WEASELWARE_EXIT%
