#!/bin/bash
# macOS: double-click to run (first time: right-click > Open if Gatekeeper blocks it)
cd "$(dirname "$0")"
python3 -c "import psutil" 2>/dev/null || python3 -m pip install --user psutil
python3 web.py
