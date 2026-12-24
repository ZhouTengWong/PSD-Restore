@echo off
setlocal
rem psd-ae-parity: read-only inspect. This script NEVER launches After Effects.
if "%~1"=="" (
  echo Usage: drag a .psd file onto this .bat, or run:
  echo   inspect.bat "path\to\your.psd"
  echo Output root: "%~dp0out"
  pause
  exit /b 1
)
if not exist "%~1" (
  echo ERROR: file not found: "%~1"
  pause
  exit /b 1
)
rem The installer records a validated Python; never trust bare "python" in PATH
rem (Windows may resolve it to a 0-byte Microsoft Store alias).
set "RT=%~dp0runtime_python.txt"
set "PY="
if exist "%RT%" (
  for /f "usebackq delims=" %%I in ("%RT%") do set "PY=%%I"
)
if not defined PY (
  echo ERROR: run the AE panel installer once first. It records a usable Python.
  pause
  exit /b 1
)
echo Read-only inspect. After Effects will NOT be launched.
echo Input : "%~1"
echo Output: "%~dp0out"
pushd "%~dp0.."
"%PY%" -m psd_ae_parity.psd_ae_parity inspect --psd "%~1" --out "%~dp0out"
echo Python exit code: %ERRORLEVEL%
popd
echo.
echo Report root: "%~dp0out\13_toolchain_runs"
echo Open the newest run folder, then report\inspect.json
pause
