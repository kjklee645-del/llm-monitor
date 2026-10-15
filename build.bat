@echo off
rem Build a standalone app for Windows. Output: dist\llm-monitor.exe
cd /d "%~dp0"
set PY=python
where py >nul 2>nul && set PY=py
if exist .build-venv rmdir /s /q .build-venv
%PY% -m venv .build-venv || goto :err
.build-venv\Scripts\pip install -q pyinstaller psutil pywebview || goto :err
.build-venv\Scripts\pyinstaller --windowed --onefile --name llm-monitor --add-data "%cd%\index.html;." --distpath dist --workpath build --specpath build web.py || goto :err
echo Done: %cd%\dist\llm-monitor.exe
pause
exit /b 0
:err
echo Build failed.
pause
exit /b 1
