@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv 2>nul
  if errorlevel 1 py -3.11 -m venv .venv 2>nul
  if errorlevel 1 python -m venv .venv
  if errorlevel 1 goto :fail
)
".venv\Scripts\python.exe" -m pip install -r requirements.txt
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m pip install rawpy
if errorlevel 1 echo RAW-only previews are unavailable, but JPEG pairing and file management will work.
start "" ".venv\Scripts\pythonw.exe" app.py
exit /b 0
:fail
echo Install failed. Install 64-bit Python 3.12 from python.org, including Tcl/Tk and the Python launcher, then try again.
pause
exit /b 1
