@echo off
setlocal
cd /d "%~dp0"
echo Optional ExifTool installation for extended camera metadata.
echo This does not modify your photos. Close PhotoSync Studio first.
where winget >nul 2>nul
if errorlevel 1 goto manual
winget install --id OliverBetz.ExifTool --exact --source winget
if errorlevel 1 goto manual
echo Installation completed. Restart PhotoSync Studio from a new command shell and press F5.
pause
exit /b 0
:manual
echo Visit the official download and installation page for portable installation.
start "" "https://exiftool.org/install.html"
echo Extract the Windows package into tools next to app.py or PhotoSyncStudio.exe.
echo Rename exiftool^(-k^).exe to exiftool.exe and retain exiftool_files.
pause
