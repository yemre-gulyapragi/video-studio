@echo off
chcp 65001 >nul
setlocal
cd /d "%~dp0"

echo [1/6] Python ortami (.venv)
if not exist ".venv\Scripts\python.exe" (
  py -3.12 -m venv .venv 2>nul || python -m venv .venv || goto :error
)
".venv\Scripts\python.exe" -m pip install --upgrade pip >nul
".venv\Scripts\python.exe" -m pip install -r backend\requirements.txt || goto :error

echo [2/6] Arayuz derleniyor (frontend)
pushd frontend
call npm install || (popd & goto :error)
call npm run build || (popd & goto :error)
popd

echo [3/6] Masaustu kabugu (Electron)
pushd desktop
call npm install || (popd & goto :error)
popd

echo [4/6] Masaustu kisayolu
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0masaustu-kisayolu.ps1" || goto :error

echo [5/6] Gorsel motoru: ComfyUI + SDXL modelleri (~12 GB, yarim kalirsa kaldigi yerden devam eder)
".venv\Scripts\python.exe" -u scripts\comfyui_kur.py || goto :error

echo [6/6] Ses motoru: Chatterbox + faster-whisper + FFmpeg (~8 GB)
".venv\Scripts\python.exe" -u scripts\ses_kur.py || goto :error

echo.
echo Kurulum tamam. Masaustundeki "Video Studio" kisayolu ile ac.
pause
exit /b 0

:error
echo.
echo Kurulum bir adimda durdu. Yukaridaki hatayi kontrol et.
pause
exit /b 1
