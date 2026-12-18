@echo off
setlocal
cd /d "%~dp0"
if not exist web\dist\index.html (
  call npm --prefix web ci || goto failed
  call npm --prefix web run build || goto failed
)
if not exist .venv\Scripts\python.exe (
  py -3.12 -m venv .venv || goto failed
)
set "PY=.venv\Scripts\python.exe"
"%PY%" -m pip install -r requirements.txt || goto failed
"%PY%" -m scripts.configure || goto failed
"%PY%" manage.py init || goto failed
choice /c YN /m "Load synthetic data and train (choose N for your own data or an existing catalog)"
if errorlevel 2 goto ready
"%PY%" manage.py seed || goto failed
:ready
choice /c YN /m "Create a dedicated administrator account"
if errorlevel 2 goto finish
"%PY%" -m scripts.operator_cli admin || goto failed
:finish
echo Setup complete. Run start.cmd
pause
exit /b 0
:failed
echo Setup failed. See README.md and the error above.
pause
exit /b 1
