@echo off
cd /d "%~dp0"
set "PY=.venv\Scripts\python.exe"
if exist "venv\Scripts\python.exe" set "PY=venv\Scripts\python.exe"
if not exist "%PY%" (
  py -3.11 -m venv .venv || python -m venv .venv || goto failed
)
"%PY%" -m pip install -r requirements.txt || goto failed
"%PY%" build.py || goto failed
pause
exit /b 0
:failed
echo Build failed. Check messages above.
pause
exit /b 1
