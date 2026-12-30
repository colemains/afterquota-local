@echo off
setlocal
cd /d "%~dp0"
set "AQL_PY=py -3"
where py >nul 2>nul
if errorlevel 1 set "AQL_PY=python"
%AQL_PY% -c "import sys; assert sys.version_info >= (3,11)" >nul 2>nul
if errorlevel 1 (
  echo Install Python 3.11 or newer from https://www.python.org/downloads/windows/ and try again.
  pause
  exit /b 1
)
%AQL_PY% -c "from zoneinfo import ZoneInfo; ZoneInfo('America/New_York')" >nul 2>nul
if errorlevel 1 (
  echo Time zone data is missing. UTC works without it.
  choice /M "Install the tzdata package from PyPI for this user"
  if not errorlevel 2 %AQL_PY% -m pip install --user tzdata
)
%AQL_PY% -m afterquota
if errorlevel 1 pause
