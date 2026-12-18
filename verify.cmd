@echo off
setlocal
cd /d "%~dp0"
call .venv\Scripts\activate.bat || goto failed
python -m pip install -r dev.txt || goto failed
python -m playwright install chromium || goto failed
python scripts\check.py || goto failed
echo Checks passed
pause
exit /b 0
:failed
echo Check failed. Read the output above.
pause
exit /b 1
