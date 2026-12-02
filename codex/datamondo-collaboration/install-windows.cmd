@echo off
setlocal
rem Installs the Python packages for the DataMondo Codex / Claude Code plugin.
rem Run it from the extracted plugin folder. It does not need administrator rights.
set "SCRIPT=%~dp0install_dependencies.py"
if not exist "%SCRIPT%" (
  echo DataMondo installer script was not found beside this file. Extract the whole ZIP first.
  pause
  exit /b 2
)
where py.exe >nul 2>nul
if errorlevel 1 (
  echo Python 3 launcher 'py.exe' was not found. Install Python 3.10 or newer from python.org
  echo with "py launcher" and "tcl/tk" selected, then run this file again.
  pause
  exit /b 2
)
py.exe -3 -B "%SCRIPT%" %*
set "RESULT=%ERRORLEVEL%"
echo.
if "%RESULT%"=="0" (
  echo Done. Now add or update the plugin in your assistant and restart it. See the README for the steps.
) else (
  echo Installer failed with exit code %RESULT%. Read the message above.
)
pause
exit /b %RESULT%
