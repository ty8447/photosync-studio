@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
 echo Run Install and Launch.bat first, then close the application.
 pause
 exit /b 1
)
".venv\Scripts\python.exe" -m pip install pyinstaller
if errorlevel 1 goto :fail
".venv\Scripts\python.exe" -m PyInstaller --noconfirm --clean --windowed --onedir --name PhotoSyncStudio --icon photosync.ico --add-data "photosync.png;." --add-data "README.md;." --add-data "docs\USER_GUIDE.md;docs" --collect-all rawpy app.py
if errorlevel 1 goto :fail
echo Build complete: dist\PhotoSyncStudio\PhotoSyncStudio.exe
 echo Keep the complete dist\PhotoSyncStudio folder together.
pause
exit /b 0
:fail
echo Build failed. Review the errors above.
pause
exit /b 1
