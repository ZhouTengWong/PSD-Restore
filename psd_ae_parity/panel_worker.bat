@echo off
setlocal
rem Headless worker for the in-AE panel. No window, no Adobe GUI process.
rem Args: %1 = PSD path, %2 = enhance / rebuild / native / inspect.
rem %3 omitted or original keeps the canvas. Zero requests a tight fit.
rem %4 ab prepares a comparison in the same isolated conversion process.
rem Legacy values from an older panel: 1 = native, 0 = rebuild.
rem The installer records a validated interpreter in runtime_python.txt.
rem Use pythonw.exe beside it so no console window flashes inside AE.
pushd "%~dp0.."
set "RT=%~dp0runtime_python.txt"
set "PY="
if exist "%RT%" (
  for /f "usebackq delims=" %%I in ("%RT%") do set "PY=%%I"
)
if not defined PY goto NOPY
set "PW="
for %%F in ("%PY%") do set "PW=%%~dpFpythonw.exe"
if not exist "%PW%" set "PW=%PY%"
set "PYTHONUTF8=1"
set "STATE=%~dp0..\output\ae_parity\13_toolchain_runs\panel_state.txt"
set "AB="
if /I "%~4"=="ab" set "AB=--prepare-ab"
set "FIT=%~3"
if /I "%FIT%"=="original" set "FIT="
if not defined FIT (
  "%PW%" -m psd_ae_parity.gui_worker --psd "%~1" --mode "%~2" %AB% --state "%STATE%"
) else (
  "%PW%" -m psd_ae_parity.gui_worker --psd "%~1" --mode "%~2" --fit-padding "%~3" %AB% --state "%STATE%"
)
set "RC=%errorlevel%"
popd
exit /b %RC%

:NOPY
echo The panel runtime is missing. Run the AE panel installer once.
popd
exit /b 1
