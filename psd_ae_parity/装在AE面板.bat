@echo off
setlocal
rem One-time install of the in-AE CEP panel.
rem Windows may put a 0-byte Microsoft Store "python.exe" alias FIRST in PATH.
rem Never use it: probe real interpreters and require the toolkit deps.
pushd "%~dp0.."
set "RT=%~dp0runtime_python.txt"
set "PY="

rem 1) Reuse and re-validate a previously detected interpreter.
if exist "%RT%" (
  for /f "usebackq delims=" %%I in ("%RT%") do call :TRY "%%I"
  if defined PY goto RUN
)

rem 2) Probe known interpreter locations; the first one with deps wins.
call :TRY "%USERPROFILE%\.workbuddy\binaries\python\envs\default\Scripts\python.exe"
if defined PY goto RUN
for /d %%D in ("%USERPROFILE%\.workbuddy\binaries\python\versions\*") do call :TRY "%%D\python.exe"
if defined PY goto RUN
for /d %%D in ("%LOCALAPPDATA%\Programs\Python\Python3*") do call :TRY "%%D\python.exe"
if defined PY goto RUN
for /d %%D in ("C:\Python3*") do call :TRY "%%D\python.exe"
if defined PY goto RUN
for /f "delims=" %%P in ('where python 2^>nul') do call :TRY "%%P"
if defined PY goto RUN

echo.
echo INSTALL FAILED: no Python with the toolkit dependencies was found.
echo Install Python 3.10+ and run: python -m pip install -r requirements.txt
echo Then run this installer again. Nothing was installed.
if not "%PSP_NO_PAUSE%"=="1" pause
popd
exit /b 1

:TRY
if defined PY exit /b 0
if not exist %1 exit /b 1
echo %~1 | "%SystemRoot%\System32\find.exe" /i "WindowsApps" >nul && exit /b 1
%1 -c "import psd_tools, PIL, numpy" >nul 2>&1
if errorlevel 1 exit /b 1
set "PY=%~1"
exit /b 0

:RUN
> "%RT%" echo %PY%
echo Using Python: %PY%
echo.
"%PY%" -m psd_ae_parity.panel_installer
set "RC=%errorlevel%"
echo.
if "%RC%"=="0" (
  echo Restart After Effects, then open the PSD panel under Window - Extensions.
  echo If it does not appear, run this installer again or check panel_install.json.
) else (
  echo INSTALL FAILED. Nothing was installed. See the message above.
)
if not "%PSP_NO_PAUSE%"=="1" pause
popd
exit /b %RC%
