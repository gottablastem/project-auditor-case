@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "check="
if /i "%~1"=="--smoke-test" set "check=--smoke-test"
pushd "%~dp0" || (
  echo Cannot open the Project Auditor folder.
  if not defined check pause
  exit /b 1
)
if not exist ".venv\Scripts\python.exe" (
  echo Use Python 3.12 or later and follow the setup steps in the repository README.md.
  popd
  if not defined check pause
  exit /b 1
)
".venv\Scripts\python.exe" app.py %check%
set "result=%errorlevel%"
popd
if not "%result%"=="0" if not defined check pause
exit /b %result%
