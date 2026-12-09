@echo off
setlocal
cd /d "%~dp0"
where py >nul 2>&1
if not errorlevel 1 (
    py -3 -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
    if not errorlevel 1 (
        py -3 "%~dp0run.py" serve
        goto done
    )
)
where python >nul 2>&1
if not errorlevel 1 (
    python -c "import sys; sys.exit(sys.version_info < (3, 10))" >nul 2>&1
    if not errorlevel 1 (
        python "%~dp0run.py" serve
        goto done
    )
)
echo Python 3.10 or later is required. See README.md for installation steps.
pause
exit /b 1
:done
if errorlevel 1 pause
