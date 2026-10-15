@echo off
rem Windows: double-click to show RAM / GPU in the taskbar tray
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
if not exist .venv %PY% -m venv .venv
.venv\Scripts\python -c "import psutil, pystray, PIL" 2>nul || .venv\Scripts\pip install -q psutil pystray pillow pywebview
rem pythonw = no console window
start "" .venv\Scripts\pythonw.exe tray.py
