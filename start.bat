@echo off
rem Windows: double-click to run
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
%PY% -c "import psutil" 2>nul || %PY% -m pip install --user psutil
%PY% web.py
pause
