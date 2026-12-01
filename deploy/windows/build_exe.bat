@echo off
rem ======================================================================================================
rem  Build the Windows exe: dist\<APP_NAME>\<APP_NAME>.exe (onedir, no console window, startup splash)
rem  and dist\<APP_NAME>-win64.zip. Copy the folder or the zip to another PC: nothing else is needed there.
rem    build_exe.bat              full build
rem    build_exe.bat console      same, with a console window (for debugging a crash)
rem  APP_NAME and DATA_DIRS come from deploy\app.env.
rem ======================================================================================================
setlocal EnableExtensions
set "HERE=%~dp0"
for %%I in ("%HERE%..\..") do set "ROOT=%%~fI"
cd /d "%ROOT%" || exit /b 1

set "APP_NAME=TACK_CONTROL"
set "ENTRY=deploy\windows\tact_exe.py"
set "DATA_DIRS=config"
for /f "usebackq eol=# tokens=1,* delims==" %%A in ("%ROOT%\deploy\app.env") do (
  if "%%A"=="APP_NAME" set "APP_NAME=%%B"
  if "%%A"=="ENTRY" set "ENTRY=%%B"
  if "%%A"=="DATA_DIRS" set "DATA_DIRS=%%B"
)

set "PY="
py -3 -c "import sys" >nul 2>nul && set "PY=py -3"
if not defined PY set "PY=python"
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv || exit /b 1
set "VPY=%ROOT%\.venv\Scripts\python.exe"
"%VPY%" -m pip install -q --upgrade pip || exit /b 1
"%VPY%" -m pip install -q -e ".[web,dev,desktop,build]" || exit /b 1

if not exist "%HERE%splash.png" (
  powershell -NoProfile -ExecutionPolicy Bypass -File "%HERE%make_splash.ps1" || exit /b 1
)

set "WINDOWED=--windowed"
if /i "%~1"=="console" set "WINDOWED=--console"

echo Building %APP_NAME% ...
"%VPY%" -m PyInstaller --noconfirm --clean --onedir %WINDOWED% --name "%APP_NAME%" ^
  --splash "%HERE%splash.png" --icon "%ROOT%\deploy\icon\takt-control.ico" --paths "%ROOT%\src" ^
  --distpath "%ROOT%\dist" --workpath "%ROOT%\build" --specpath "%ROOT%\build" ^
  --collect-submodules tactmon --collect-data tactmon --collect-all uvicorn --collect-all webview ^
  "%ROOT%\%ENTRY%" || exit /b 1

rem data the operator may edit sits next to the exe, not inside the bundle
set "DIST=%ROOT%\dist\%APP_NAME%"
for %%D in (%DATA_DIRS:,= %) do (
  xcopy /E /I /Y /Q "%ROOT%\%%D" "%DIST%\%%D\" >nul || exit /b 1
)
if exist "%DIST%\config\config.yaml" del /q "%DIST%\config\config.yaml"
mkdir "%DIST%\history" 2>nul

set "ZIP=%ROOT%\dist\%APP_NAME%-win64.zip"
if exist "%ZIP%" del /q "%ZIP%"
powershell -NoProfile -Command "Compress-Archive -Path '%DIST%' -DestinationPath '%ZIP%' -Force" || exit /b 1

echo.
echo Built: %DIST%\%APP_NAME%.exe
echo Zip  : %ZIP%
exit /b 0
