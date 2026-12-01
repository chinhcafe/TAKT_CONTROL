@echo off
rem Double-click: deploy the tact monitor to a station Pi (copy, install, start at boot, open the screen, check).
rem All the work is done by deploy_to_pi.bat deploy; this file only asks for the address.
setlocal EnableExtensions
cd /d "%~dp0"
echo.
echo  TACK_CONTROL - field deployment to a Raspberry Pi
echo.
call deploy_to_pi.bat host
echo.
set "ADDR="
set /p "ADDR=Pi address (Enter = keep the one above): "
call deploy_to_pi.bat deploy %ADDR%
if errorlevel 1 goto failed
echo.
set "AGAIN="
set /p "AGAIN=Reboot the Pi now to prove it starts by itself? [y/N]: "
if /i "%AGAIN%"=="y" call deploy_to_pi.bat reboot
if errorlevel 1 goto failed
echo.
echo DONE.
pause
exit /b 0
:failed
echo.
echo FAILED - read the messages above.
pause
exit /b 1
