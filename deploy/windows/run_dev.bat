@echo off
rem ======================================================================================================
rem  Run the tact monitor from source on this PC: demo configuration, simulated signals, desktop window.
rem    run_dev.bat          start it (creates .venv on the first run)
rem    run_dev.bat web      start it without a window: open http://127.0.0.1:8000 in a browser
rem    run_dev.bat test     pytest
rem    run_dev.bat password set|reset [--hub]   change or reset the admin password (see docs\DEPLOY_PI.md section 7)
rem ======================================================================================================
setlocal EnableExtensions
set "HERE=%~dp0"
for %%I in ("%HERE%..\..") do set "ROOT=%%~fI"
cd /d "%ROOT%" || exit /b 1

call :find_python || exit /b 1
if not exist ".venv\Scripts\python.exe" (
  echo Creating .venv with %PY% ...
  %PY% -m venv .venv || exit /b 1
)
set "VPY=%ROOT%\.venv\Scripts\python.exe"
"%VPY%" -m pip install -q --upgrade pip || exit /b 1
"%VPY%" -m pip install -q -e ".[web,dev,desktop]" || exit /b 1

if /i "%~1"=="password" (
  rem  run_dev.bat password set | reset [--hub]
  "%VPY%" -m tactmon.admin_tool %2 --config config/demo.yaml %3
  exit /b %errorlevel%
)
if /i "%~1"=="test" (
  "%VPY%" -m pytest -q
  exit /b %errorlevel%
)
if /i "%~1"=="web" (
  echo Open http://127.0.0.1:8000 in a browser. Close this window to stop.
  "%VPY%" -m tactmon --config config/demo.yaml --dev
  exit /b %errorlevel%
)
"%VPY%" -m tactmon --config config/demo.yaml --dev --window
exit /b %errorlevel%

:find_python
rem prefer the py launcher (python.exe from the Microsoft Store is only a stub)
set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY (
  python -c "import sys" >nul 2>nul && set "PY=python"
)
if not defined PY (
  echo Python 3.11 or newer was not found. Install it from python.org, then run this again.
  exit /b 1
)
exit /b 0
