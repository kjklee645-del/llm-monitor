#!/bin/bash
# Build a standalone app for THIS OS (Linux / macOS).
# Linux needs system GTK WebKit: sudo apt install python3-gi gir1.2-webkit2-4.1
set -e
cd "$(dirname "$0")"
rm -rf .build-venv build dist
if [ "$(uname)" = "Darwin" ]; then
  python3 -m venv .build-venv
  MODE="--windowed --onedir --name LLM-Monitor"            # -> dist/LLM-Monitor.app
else
  python3 -m venv --system-site-packages .build-venv       # uses the system's PyGObject (gi) for GTK
  MODE="--windowed --onefile --name llm-monitor"           # -> dist/llm-monitor
fi
.build-venv/bin/pip install -q pyinstaller psutil pywebview
.build-venv/bin/pyinstaller $MODE --add-data "$PWD/index.html:." --add-data "$PWD/llm_monitor.py:." --distpath dist --workpath build --specpath build web.py
echo "Done: $(pwd)/dist"
