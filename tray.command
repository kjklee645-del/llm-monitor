#!/bin/bash
# macOS: double-click to show RAM / GPU in the menu bar (first time: right-click > Open)
cd "$(dirname "$0")"
[ -d .venv ] || python3 -m venv .venv
.venv/bin/python -c "import psutil, rumps" 2>/dev/null || .venv/bin/pip install -q psutil rumps pywebview
nohup .venv/bin/python tray.py >/dev/null 2>&1 &
echo "Menu bar monitor started. You can close this window."
