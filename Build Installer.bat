@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run Install and Launch.bat first, then close the application.
 exit /b 1
)
".venv\Scripts\python.exe" -m pip install -q pyinstaller || exit /b 1
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --onedir --name PhotoSyncStudio --icon photosync.ico --add-data "photosync.png;." --add-data "README.md;." --add-data "docs\USER_GUIDE.md;docs" --collect-all rawpy --hidden-import pystray._win32 app.py || exit /b 1
set "ISCC=%LOCALAPPDATA%\Programs\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" set "ISCC=%ProgramFiles(x86)%\Inno Setup 6\ISCC.exe"
if not exist "%ISCC%" (
 echo Install Inno Setup 6 from https://jrsoftware.org/isinfo.php and run this again.
 exit /b 1
)
"%ISCC%" /Q installer.iss || exit /b 1
echo Installer created in dist\installer
