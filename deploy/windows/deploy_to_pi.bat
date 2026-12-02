@echo off
rem ======================================================================================================
rem  Copy the tact monitor from this PC to a Raspberry Pi over SSH and run things there.
rem  Needs only what Windows 10/11 ships: the OpenSSH client (ssh, ssh-keygen, scp) and tar.
rem  Same approach as S-DESK (deploy_to_pi.bat): tar over ssh, no rsync/git on the Pi needed. The two projects can share one Pi:
rem  this one lives in ~/TAKT_CONTROL and uses port 8100, S-DESK lives in ~/S_DESK.
rem
rem    deploy_to_pi.bat                 copy the code to the Pi                              (same as: push)
rem    deploy_to_pi.bat deploy [ADDR] [window|max|kiosk] [force]
rem                                     FIELD DEPLOY in one command: SSH key if needed, copy, install, field config, start at boot,
rem                                     open the station screen, check.     (double-click version: deploy_field.bat)
rem                                     Refused while a shift is open on the Pi (nothing is copied), unless "force".
rem    deploy_to_pi.bat check           is the Pi ready for the floor? (no copy)
rem    deploy_to_pi.bat line-import FILE.xlsx [STATION]
rem                                     load the line configuration file into the Pi: checked on this PC, copied, previewed,
rem                                     confirmed, applied (the service is stopped and started around it). Refused during a shift.
rem                                     Without STATION the same file can go to every Pi: the shared part is loaded, the whole
rem                                     file is kept on the Pi, and the station is chosen on the Pi's screen (Settings, Workers).
rem    deploy_to_pi.bat line-export [DIR]
rem                                     export the Pi's current configuration to DIR (default line_configs\)
rem    deploy_to_pi.bat reboot          reboot the Pi, wait for it, then check that everything came up by itself
rem    deploy_to_pi.bat host ADDR       set the Pi address (ADDR or user@ADDR); without ADDR it shows the current one
rem    deploy_to_pi.bat config          change address, user, SSH port, folder (asks, Enter keeps the value)
rem    deploy_to_pi.bat show            show the target in use
rem    deploy_to_pi.bat key             make an SSH key and install it on the Pi: no more password prompts
rem    deploy_to_pi.bat forget          forget the Pi's host key (after reinstalling the Pi at the same address)
rem    deploy_to_pi.bat setup           push, then create the venv and install everything on the Pi (takt.sh setup)
rem    deploy_to_pi.bat status          state of the Pi: versions, server, display, power
rem    deploy_to_pi.bat test            push, then run the unit tests on the Pi (Python 3.11 check)
rem    deploy_to_pi.bat verify [PART]   push, then run the Pi verification suite: env gpio evdev e2e perf line ui all
rem    deploy_to_pi.bat run             push, then start the demo backend on the Pi (random worker, fast clock) and open its screen
rem    deploy_to_pi.bat stop            stop the backend and close the window on the Pi
rem    deploy_to_pi.bat window [WxH]    open the UI on the Pi's own screen
rem    deploy_to_pi.bat shot [NAME]     screenshot of the Pi's screen, copied back to history\pi_screens\
rem    deploy_to_pi.bat logs            last lines of the backend log on the Pi
rem    deploy_to_pi.bat fetch           copy the newest verification report + screenshots back to history\pi_verify\
rem    deploy_to_pi.bat takt ...        push, then run deploy/pi/takt.sh on the Pi with the words that follow
rem    deploy_to_pi.bat sh LINE         run a command on the Pi (no push): deploy/pi/takt.sh with the words that follow
rem    deploy_to_pi.bat get PATH [DIR]  copy a file or folder from the Pi (PATH under the project folder) to DIR, default history\pi_get
rem    deploy_to_pi.bat shell           open an SSH session on the Pi
rem
rem  WHERE THE TARGET IS SET: deploy\windows\pi_target.ini (PI_HOST, PI_USER, PI_PORT, PI_DIR), created on first run, not committed.
rem  An environment variable of the same name wins for one run. The PASSWORD is never stored: run "key" once.
rem  Not copied: .venv, .git, caches, graphify-out, data, history, docs\screenshots, and the Pi's own config\config.yaml.
rem ======================================================================================================
setlocal EnableExtensions

set "HERE=%~dp0"
if /i "%~1"=="help" goto show_help
for %%I in ("%HERE%..\..") do set "ROOT=%%~fI"
set "ENV_HOST=%PI_HOST%"
set "ENV_USER=%PI_USER%"
set "ENV_PORT=%PI_PORT%"
set "ENV_DIR=%PI_DIR%"
set "PI_HOST=raspberrypi.local"
set "PI_USER=pi"
set "PI_PORT=22"
set "PI_DIR=TAKT_CONTROL"
set "TARGET_FILE=%HERE%pi_target.ini"
if not exist "%TARGET_FILE%" (
  call :save_target
  echo Created %TARGET_FILE%  -  put the Pi address in PI_HOST, or run: deploy_to_pi.bat host ADDRESS
)
for /f "usebackq eol=# tokens=1,* delims== " %%A in ("%TARGET_FILE%") do (
  if /i "%%A"=="PI_HOST" set "PI_HOST=%%B"
  if /i "%%A"=="PI_USER" set "PI_USER=%%B"
  if /i "%%A"=="PI_PORT" set "PI_PORT=%%B"
  if /i "%%A"=="PI_DIR" set "PI_DIR=%%B"
)
if defined ENV_HOST set "PI_HOST=%ENV_HOST%"
if defined ENV_USER set "PI_USER=%ENV_USER%"
if defined ENV_PORT set "PI_PORT=%ENV_PORT%"
if defined ENV_DIR set "PI_DIR=%ENV_DIR%"

where ssh >nul 2>nul
if errorlevel 1 (
  echo ssh was not found. Turn on "OpenSSH Client" in Settings ^> Apps ^> Optional features.
  exit /b 1
)
where tar >nul 2>nul
if errorlevel 1 (
  echo tar was not found. Windows 10 1803 or newer includes it.
  exit /b 1
)

set "SSH_OPTS=-p %PI_PORT% -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=15"
set "DEST=%PI_USER%@%PI_HOST%"

set "CMD=%~1"
if not defined CMD set "CMD=push"
if /i "%CMD%"=="push"   goto do_push
if /i "%CMD%"=="deploy" goto do_deploy
if /i "%CMD%"=="check"  goto do_check
if /i "%CMD%"=="line-import" goto do_line_import
if /i "%CMD%"=="line-export" goto do_line_export
if /i "%CMD%"=="reboot" goto do_reboot
if /i "%CMD%"=="host"   goto do_host
if /i "%CMD%"=="config" goto do_config
if /i "%CMD%"=="show"   goto do_show
if /i "%CMD%"=="key"    goto do_key
if /i "%CMD%"=="forget" goto do_forget
if /i "%CMD%"=="setup"  goto do_setup
if /i "%CMD%"=="status" goto do_status
if /i "%CMD%"=="test"   goto do_test
if /i "%CMD%"=="verify" goto do_verify
if /i "%CMD%"=="run"    goto do_run
if /i "%CMD%"=="stop"   goto do_stop
if /i "%CMD%"=="window" goto do_window
if /i "%CMD%"=="shot"   goto do_shot
if /i "%CMD%"=="logs"   goto do_logs
if /i "%CMD%"=="fetch"  goto do_fetch
if /i "%CMD%"=="takt"   goto do_takt
if /i "%CMD%"=="sh"     goto do_sh
if /i "%CMD%"=="get"    goto do_get
if /i "%CMD%"=="shell"  goto do_shell
echo Unknown command: %CMD%
goto show_help

:show_help
setlocal EnableDelayedExpansion
for /f "usebackq delims=" %%L in (`findstr /b /c:"rem  " "%~f0"`) do (
  set "LINE=%%L"
  echo !LINE:~4!
)
exit /b 0

rem ------------------------------------------------------------------------------------------------------
:do_deploy
set "MODE="
set "FORCE="
set "NEWADDR="
for %%A in (%2 %3 %4) do (
  if /i "%%A"=="force" (set "FORCE=force") else if /i "%%A"=="window" (set "MODE=window") else if /i "%%A"=="max" (set "MODE=max") else if /i "%%A"=="kiosk" (set "MODE=kiosk") else set "NEWADDR=%%A"
)
if defined NEWADDR (
  call :apply_address "%NEWADDR%"
  call :save_target
)
set "DEST=%PI_USER%@%PI_HOST%"
echo === Field deploy to %DEST%:~/%PI_DIR%
call :need_link
if errorlevel 1 exit /b 1
rem checked BEFORE copying: the running station serves its web files straight from the copied folder
if not defined FORCE (
  ssh %SSH_OPTS% %DEST% "curl -fs -m 3 http://127.0.0.1:8100/api/v1/state | grep -q shift_id"
  if not errorlevel 1 (
    echo A shift is OPEN on this Pi. Nothing was copied. End the shift first, or add the word: force
    exit /b 1
  )
)
call :push_files
if errorlevel 1 exit /b 1
call :takt_remote deploy %MODE% %FORCE%
exit /b %errorlevel%

:do_line_import
if "%~2"=="" (
  echo usage: deploy_to_pi.bat line-import FILE.xlsx [STATION]
  exit /b 1
)
if not exist "%~2" (
  echo File not found: %~2
  exit /b 1
)
rem find the mistakes here, before anything is sent
set "LOCALPY=%ROOT%\.venv\Scripts\python.exe"
if exist "%LOCALPY%" (
  "%LOCALPY%" -m tactmon.linefile check "%~f2"
  if errorlevel 1 exit /b 1
)
ssh %SSH_OPTS% %DEST% "mkdir -p ~/%PI_DIR%/history"
if errorlevel 1 exit /b 1
scp -q -P %PI_PORT% -o StrictHostKeyChecking=accept-new "%~f2" %DEST%:%PI_DIR%/history/line_import.xlsx
if errorlevel 1 exit /b 1
call :takt_remote line-import history/line_import.xlsx %3
set "RC=%errorlevel%"
rem the file holds worker names: do not leave a copy behind
ssh %SSH_OPTS% %DEST% "rm -f ~/%PI_DIR%/history/line_import.xlsx"
exit /b %RC%

:do_line_export
set "EDEST=%~2"
if not defined EDEST set "EDEST=%ROOT%\line_configs"
call :takt_remote line-export history/line_export.xlsx
if errorlevel 1 exit /b 1
if not exist "%EDEST%" mkdir "%EDEST%"
scp -q -P %PI_PORT% -o StrictHostKeyChecking=accept-new %DEST%:%PI_DIR%/history/line_export.xlsx "%EDEST%\line_%PI_HOST%.xlsx"
if errorlevel 1 exit /b 1
ssh %SSH_OPTS% %DEST% "rm -f ~/%PI_DIR%/history/line_export.xlsx"
echo Saved: %EDEST%\line_%PI_HOST%.xlsx
exit /b 0

:do_check
call :takt_remote check
exit /b %errorlevel%

:do_reboot
echo Rebooting %DEST% ...
ssh -t %SSH_OPTS% %DEST% "sudo systemctl reboot"
ping -n 21 127.0.0.1 >nul
set /a TRIES=0
:wait_ssh
ssh %SSH_OPTS% -o BatchMode=yes -o ConnectTimeout=5 %DEST% true >nul 2>nul
if not errorlevel 1 goto back_up
set /a TRIES+=1
if %TRIES% GEQ 30 (
  echo The Pi did not come back. Check power and network, then run:  deploy_to_pi.bat check
  exit /b 1
)
ping -n 6 127.0.0.1 >nul
goto wait_ssh
:back_up
echo The Pi is back. Waiting for the station to start by itself...
call :takt_remote check --wait 120
exit /b %errorlevel%

rem ------------------------------------------------------------------------------------------------------
:save_target
> "%TARGET_FILE%" echo # Target of deploy_to_pi.bat. One KEY=VALUE per line, no quotes. Lines starting with # are comments.
>> "%TARGET_FILE%" echo # Edit this file, or run:  deploy_to_pi.bat host ADDRESS   or   deploy_to_pi.bat config
>> "%TARGET_FILE%" echo # A variable of the same name in the environment wins over this file for one run.
>> "%TARGET_FILE%" echo # The password is never stored here: use deploy_to_pi.bat key once.
>> "%TARGET_FILE%" echo PI_HOST=%PI_HOST%
>> "%TARGET_FILE%" echo PI_USER=%PI_USER%
>> "%TARGET_FILE%" echo PI_PORT=%PI_PORT%
>> "%TARGET_FILE%" echo PI_DIR=%PI_DIR%
exit /b 0

:apply_address
set "A=%~1"
if "%A:@=%"=="%A%" (
  set "PI_HOST=%A%"
) else (
  for /f "tokens=1,2 delims=@" %%a in ("%A%") do (
    set "PI_USER=%%a"
    set "PI_HOST=%%b"
  )
)
exit /b 0

:do_host
if "%~2"=="" (
  echo Current Pi: %PI_USER%@%PI_HOST%      ^(set in %TARGET_FILE%^)
  echo Change it:  deploy_to_pi.bat host ADDRESS      or edit PI_HOST in that file
  exit /b 0
)
call :apply_address "%~2"
call :save_target
echo Saved: %PI_USER%@%PI_HOST%  port %PI_PORT%  folder ~/%PI_DIR%    ^(%TARGET_FILE%^)
if defined ENV_HOST echo NOTE: the environment variable PI_HOST=%ENV_HOST% still wins over the file in this window.
exit /b 0

:do_show
echo Target      : %PI_USER%@%PI_HOST%   ssh port %PI_PORT%   folder ~/%PI_DIR%
echo Settings    : %TARGET_FILE%
if defined ENV_HOST echo Note        : PI_HOST comes from the environment variable, not from the file
if exist "%USERPROFILE%\.ssh\id_ed25519.pub" (echo SSH key     : %USERPROFILE%\.ssh\id_ed25519.pub exists) else (echo SSH key     : none yet, run: deploy_to_pi.bat key)
echo Password    : never stored; ssh asks for it unless the key is installed
exit /b 0

:do_config
echo Current target: %PI_USER%@%PI_HOST%   ssh port %PI_PORT%   folder ~/%PI_DIR%
echo Press Enter on a question to keep the value shown in [ ].
echo.
set "IN="
set /p "IN=Pi address, or user@address [%PI_HOST%]: "
if defined IN call :apply_address "%IN%"
set "IN="
set /p "IN=User name [%PI_USER%]: "
if defined IN set "PI_USER=%IN%"
set "IN="
set /p "IN=SSH port [%PI_PORT%]: "
if defined IN set "PI_PORT=%IN%"
set "IN="
set /p "IN=Folder on the Pi, under the home folder [%PI_DIR%]: "
if defined IN set "PI_DIR=%IN%"
call :save_target
echo.
echo Saved: %PI_USER%@%PI_HOST%  port %PI_PORT%  folder ~/%PI_DIR%    (%TARGET_FILE%)
set "IN="
set /p "IN=Install the SSH key now? [y/N]: "
if /i not "%IN%"=="y" exit /b 0
set "SSH_OPTS=-p %PI_PORT% -o StrictHostKeyChecking=accept-new -o ServerAliveInterval=15"
set "DEST=%PI_USER%@%PI_HOST%"
goto do_key

:do_forget
if "%PI_PORT%"=="22" (set "KH=%PI_HOST%") else (set "KH=[%PI_HOST%]:%PI_PORT%")
ssh-keygen -R "%KH%"
exit /b %errorlevel%

rem ------------------------------------------------------------------------------------------------------
:push_files
echo Copying %ROOT%
echo      to %DEST%:~/%PI_DIR%   ^(port %PI_PORT%^)
rem CRLF is stripped from the shell scripts after unpacking (a CRLF shebang makes bash fail with "bad interpreter").
tar -cf - -C "%ROOT%" --exclude=.venv --exclude=.git --exclude=__pycache__ --exclude=*.pyc --exclude=.pytest_cache --exclude=graphify-out --exclude=data --exclude=history --exclude=docs/screenshots --exclude=config/config.yaml --exclude=pi_target.ini --exclude=*.xlsx --exclude=line_configs --exclude=deploy/windows --exclude=dist --exclude=build --exclude=*.egg-info . | ssh %SSH_OPTS% %DEST% "export LC_ALL=C && mkdir -p ~/%PI_DIR% && cd ~/%PI_DIR% && cat > .push_new.tar && tar -tf .push_new.tar | grep -v '/$' | sed 's#^\./##' | sort > .push_new.list && if [ -f .push_manifest ]; then comm -23 .push_manifest .push_new.list | xargs -r -d '\n' rm -f --; fi && tar -xf .push_new.tar && rm -f .push_new.tar && mv .push_new.list .push_manifest && find deploy -type f -name '*.sh' -exec sed -i 's/\r$//' {} + && chmod +x deploy/pi/*.sh && echo copied: $(wc -l < .push_manifest) files"
if errorlevel 1 (
  echo.
  echo The copy FAILED. Check the target with:  deploy_to_pi.bat show   and change it with:  deploy_to_pi.bat config
  echo If ssh says the host key CHANGED, the Pi was reinstalled: run  deploy_to_pi.bat forget
  exit /b 1
)
exit /b 0

:do_push
call :push_files
exit /b %errorlevel%

:do_key
call :install_key
exit /b %errorlevel%

:need_link
rem Reach the Pi with the key we have. Retried: the Wi-Fi link to the Pi can drop for a few seconds.
rem Only "Permission denied" means the key is not on the Pi yet; any other failure is the network.
set "SSHERR=%TEMP%\takt_ssh_%RANDOM%.txt"
set /a LINK_TRIES=0
:link_try
ssh %SSH_OPTS% -o BatchMode=yes -o ConnectTimeout=15 %DEST% true > "%SSHERR%" 2>&1
if not errorlevel 1 (
  del "%SSHERR%" >nul 2>nul
  exit /b 0
)
set /a LINK_TRIES+=1
if %LINK_TRIES% LSS 3 (
  ping -n 4 127.0.0.1 >nul
  goto link_try
)
findstr /i /c:"Permission denied" "%SSHERR%" >nul
if not errorlevel 1 (
  del "%SSHERR%" >nul 2>nul
  echo No SSH key on this Pi yet. Installing the key:
  call :install_key
  exit /b %errorlevel%
)
echo.
type "%SSHERR%"
del "%SSHERR%" >nul 2>nul
echo The Pi did not answer at %PI_HOST% port %PI_PORT% ^(3 tries^). Nothing was copied or changed.
echo Check that the Pi is on, on the same network as this PC, and that its address is still %PI_HOST%
echo ^(deploy_to_pi.bat show^). Then run this again.
exit /b 1

:install_key
if not exist "%USERPROFILE%\.ssh\id_ed25519.pub" (
  echo Making an SSH key ^(no passphrase^)...
  if not exist "%USERPROFILE%\.ssh" mkdir "%USERPROFILE%\.ssh"
  ssh-keygen -t ed25519 -f "%USERPROFILE%\.ssh\id_ed25519" -N ""
)
echo Installing the key on %DEST% ^(type the Pi password once^)...
type "%USERPROFILE%\.ssh\id_ed25519.pub" | ssh %SSH_OPTS% %DEST% "mkdir -p ~/.ssh && chmod 700 ~/.ssh && cat >> ~/.ssh/authorized_keys && sort -u -o ~/.ssh/authorized_keys ~/.ssh/authorized_keys && chmod 600 ~/.ssh/authorized_keys && echo key installed"
exit /b %errorlevel%

:takt_remote
rem  usage: call :takt_remote  <words for takt.sh>   (no push)
ssh -t %SSH_OPTS% %DEST% "cd ~/%PI_DIR% && bash deploy/pi/takt.sh %*"
exit /b %errorlevel%

:do_setup
call :push_files
if errorlevel 1 exit /b 1
call :takt_remote setup %2 %3
exit /b %errorlevel%

:do_status
call :takt_remote status
exit /b %errorlevel%

:do_test
call :push_files
if errorlevel 1 exit /b 1
call :takt_remote test
exit /b %errorlevel%

:do_verify
call :push_files
if errorlevel 1 exit /b 1
if "%~2"=="" (call :takt_remote verify all) else (call :takt_remote verify %2 %3 %4)
exit /b %errorlevel%

:do_run
call :push_files
if errorlevel 1 exit /b 1
call :takt_remote restart -- --sim-speed 30 --sim-start 11:44 --random-sim --seed 7 --dev
call :takt_remote window 820x560
exit /b %errorlevel%

:do_stop
call :takt_remote unwindow
call :takt_remote stop
exit /b %errorlevel%

:do_window
call :takt_remote window %2
exit /b %errorlevel%

:do_shot
set "SHOTNAME=%~2"
if not defined SHOTNAME set "SHOTNAME=pi_screen"
ssh %SSH_OPTS% %DEST% "cd ~/%PI_DIR% && bash deploy/pi/takt.sh shot %SHOTNAME%" >nul
if errorlevel 1 exit /b 1
if not exist "%ROOT%\history\pi_screens" mkdir "%ROOT%\history\pi_screens"
scp -q -P %PI_PORT% -o StrictHostKeyChecking=accept-new %DEST%:~/%PI_DIR%/history/screens/%SHOTNAME%.png "%ROOT%\history\pi_screens\%SHOTNAME%.png"
echo %ROOT%\history\pi_screens\%SHOTNAME%.png
exit /b %errorlevel%

:do_logs
ssh %SSH_OPTS% %DEST% "tail -n 60 ~/%PI_DIR%/history/takt.log"
exit /b %errorlevel%

:do_fetch
set "RUN="
ssh %SSH_OPTS% %DEST% "cat ~/%PI_DIR%/history/pi_verify/LATEST" > "%TEMP%\takt_latest_run.txt" 2>nul
if exist "%TEMP%\takt_latest_run.txt" set /p RUN=< "%TEMP%\takt_latest_run.txt"
if not defined RUN (
  echo Could not read the newest verification run of the Pi. Run:  deploy_to_pi.bat verify
  exit /b 1
)
set "FDEST=%ROOT%\history\pi_verify"
if not exist "%FDEST%" mkdir "%FDEST%"
echo Newest run on the Pi: %RUN%
scp -q -r -P %PI_PORT% -o StrictHostKeyChecking=accept-new %DEST%:~/%PI_DIR%/history/pi_verify/%RUN% "%FDEST%"
if errorlevel 1 exit /b 1
echo Report : %FDEST%\%RUN%\report.md
exit /b 0

:do_takt
call :push_files
if errorlevel 1 exit /b 1
call :takt_remote %~2 %~3 %~4 %~5 %~6 %~7 %~8 %~9
exit /b %errorlevel%

:do_sh
call :takt_remote %~2 %~3 %~4 %~5 %~6 %~7 %~8 %~9
exit /b %errorlevel%

:do_get
if "%~2"=="" (
  echo usage: deploy_to_pi.bat get PATH [LOCAL_FOLDER]      PATH is relative to the project folder on the Pi
  exit /b 1
)
set "GDEST=%~3"
if not defined GDEST set "GDEST=%ROOT%\history\pi_get"
if not exist "%GDEST%" mkdir "%GDEST%"
scp -q -r -P %PI_PORT% -o StrictHostKeyChecking=accept-new %DEST%:~/%PI_DIR%/%~2 "%GDEST%"
if errorlevel 1 exit /b 1
echo Saved in %GDEST%
exit /b 0

:do_shell
ssh %SSH_OPTS% %DEST%
exit /b %errorlevel%
