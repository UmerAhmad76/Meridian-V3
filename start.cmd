@echo off
setlocal
cd /d "%~dp0"
if not exist .venv\Scripts\python.exe (
 echo Run setup.cmd first.
 pause
 exit /b 1
)
start "Meridian event worker" cmd /k .venv\Scripts\python.exe manage.py worker
echo Open http://127.0.0.1:8000 after startup. Stop both windows with Ctrl+C.
.venv\Scripts\python.exe manage.py serve
pause
