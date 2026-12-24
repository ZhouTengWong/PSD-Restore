@echo off
setlocal
rem psd-ae-parity: full repair run. This script LAUNCHES the local After Effects.
if "%~1"=="" (
  echo Usage: drag a .psd file onto this .bat, or run:
  echo   repair.bat "path\to\your.psd"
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
echo.
echo ===== WARNING =========================================
echo This run WILL LAUNCH the local Adobe After Effects.
echo Requires Windows + Adobe After Effects 2027.
echo Existing GUI AE projects are PROTECTED: they are never
echo closed, saved or overwritten. Only NEW windowless AE
echo processes started by this run are cleaned up.
echo No dialogs are shown. The PSD file stays read-only.
echo =======================================================
echo.
echo Press any key to continue, or close this window to cancel.
pause
echo Input : "%~1"
echo Output: "%~dp0out"
pushd "%~dp0.."
"%PY%" -m psd_ae_parity.psd_ae_parity --profile safe run --psd "%~1" --out "%~dp0out" --allow-ae
echo Python exit code: %ERRORLEVEL%
popd
echo.
echo Report root: "%~dp0out\13_toolchain_runs"
echo Open the newest run folder, then report\run_result.json
pause
