@echo off
rem ============================================================
rem  pack_pi.bat - Dong goi ma + file cau hinh chuyen + thu vien Pi thanh mot file tar.gz
rem  Double-click: opens the numbered menu.
rem  Command line: pack_pi.bat pack check list
rem  NOPAUSE=1 skips the final pause (scripts, tests).
rem ============================================================
chcp 65001 >nul
cd /d "%~dp0"
if exist "%~dp0..\.venv\Scripts\python.exe" (set "PY=%~dp0..\.venv\Scripts\python.exe") else (set "PY=python")
"%PY%" "%~dp0pack_pi.py" %*
set "RESULT=%ERRORLEVEL%"
echo.
if not defined NOPAUSE pause
exit /b %RESULT%
