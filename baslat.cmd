@echo off
cd /d "%~dp0"
if not exist "desktop\node_modules\electron\dist\electron.exe" (
  echo Once kurulum.cmd dosyasini calistir.
  pause
  exit /b 1
)
start "" "desktop\node_modules\electron\dist\electron.exe" "%~dp0desktop"
