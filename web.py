#!/usr/bin/env python3
"""Web UI + history for the LLM monitor.
Usage: python3 web.py [port=8765] [interval_sec=2]   then open http://localhost:8765
Samples are appended to history.csv (this machine) and history_extra.jsonl (linked machines, tok/s) next to this file.
"""
import csv, json, os, shutil, subprocess, sys, threading, time, urllib.request, webbrowser
from collections import deque
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

import psutil
from llm_monitor import stats

HERE = os.path.dirname(os.path.abspath(__file__))
# PyInstaller build: bundled index.html unpacks to a temp dir; history goes to ~/.llm-monitor
# (inside a macOS .app bundle is read-only when run from Downloads)
RES_DIR = getattr(sys, "_MEIPASS", HERE)
DATA_DIR = os.path.join(os.path.expanduser("~"), ".llm-monitor") if getattr(sys, "frozen", False) else HERE
os.makedirs(DATA_DIR, exist_ok=True)
CSV_PATH = os.path.join(DATA_DIR, "history.csv")
EXTRA_PATH = os.path.join(DATA_DIR, "history_extra.jsonl")
FIELDS = ["time", "cpu", "ram_pct", "ram_used_gb", "swap_pct", "gpu_util", "gpu_temp", "gpu_mem_used_gb", "models"]
PORT = int(sys.argv[1]) if len(sys.argv) > 1 else 8765
INTERVAL = float(sys.argv[2]) if len(sys.argv) > 2 else 2.0
MAX_POINTS = int(24 * 3600 / INTERVAL)  # graph keeps the last 24h in memory; older rows stay only in the CSV

history = deque(maxlen=MAX_POINTS)
latest = {}


def flat(s):
    # shortcut: history tracks only the first GPU, extend FIELDS if you run multi-GPU
    g = (s["gpus"] or [{}])[0]
    return {"time": round(s["time"], 1), "cpu": s["cpu"], "ram_pct": s["ram_pct"],
            "ram_used_gb": round(s["ram_used_gb"], 2), "swap_pct": s["swap_pct"],
            "gpu_util": g.get("util"), "gpu_temp": g.get("temp"),
            "gpu_mem_used_gb": None if g.get("mem_used_gb") is None else round(g["mem_used_gb"], 2),
            "models": ";".join(f"{m['name']}({m['size_gb']:.1f}GB)" for m in s["models"] or [])}


def extra(s):
    """Linked machines and tok/s, as flat keys like "spark-c864.gpu_util"; {} when there are none."""
    x = {}
    for p in s["peers"]:
        if p["ok"]:
            r = flat(p)
            x.update({f"{p['host']}.{k}": r[k] for k in ("cpu", "ram_used_gb", "gpu_util", "gpu_temp", "gpu_mem_used_gb")})
    rates = [m["tok_s"] for m in s["llms"] if m["tok_s"] is not None]
    if rates:
        x["tok_s"] = round(sum(rates), 1)
    return x


def load_history():
    if not os.path.exists(CSV_PATH):
        return
    cutoff = time.time() - 24 * 3600
    with open(CSV_PATH, newline="", encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                r = {k: (row[k] if k == "models" else (float(row[k]) if row[k] else None)) for k in FIELDS}
            except (KeyError, ValueError):
                continue  # skip corrupt / old-format rows
            if r["time"] and r["time"] >= cutoff:
                history.append(r)
    if not os.path.exists(EXTRA_PATH):
        return
    by_time = {r["time"]: r for r in history}
    with open(EXTRA_PATH, encoding="utf-8") as f:
        for line in f:
            try:
                x = json.loads(line)
                by_time.get(x["time"], {}).update(x)
            except (ValueError, KeyError, TypeError):
                continue  # half-written line


def sampler():
    global latest
    psutil.cpu_percent()  # first call always returns 0; prime it
    new_file = not os.path.exists(CSV_PATH)
    with open(CSV_PATH, "a", newline="", encoding="utf-8") as f, open(EXTRA_PATH, "a", encoding="utf-8") as fx:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        if new_file:
            w.writeheader()
        while True:
            time.sleep(INTERVAL)
            s = stats()
            row, x = flat(s), extra(s)
            latest = s
            history.append({**row, **x})
            w.writerow(row)
            f.flush()
            if x:
                fx.write(json.dumps({"time": row["time"], **x}) + "\n")
                fx.flush()


APP_BROWSERS = [  # Chromium-based browsers support --app: a standalone window without tabs/address bar
    "google-chrome", "chromium", "chromium-browser", "microsoft-edge", "chrome", "msedge",
    "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
    "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
    r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe",
    r"C:\Program Files\Google\Chrome\Application\chrome.exe",
]


def open_window(url):
    for b in APP_BROWSERS:
        exe = shutil.which(b) or (b if os.path.isfile(b) else None)
        if exe:
            subprocess.Popen([exe, f"--app={url}", "--window-size=1100,820"],
                             stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            return
    webbrowser.open(url)  # no Chromium browser (e.g. Safari/Firefox only): normal tab


class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        if self.path == "/":
            with open(os.path.join(RES_DIR, "index.html"), "rb") as f:
                self._send(f.read(), "text/html; charset=utf-8")
        elif self.path == "/api/now":
            self._send(json.dumps(latest).encode(), "application/json")
        elif self.path.startswith("/api/history"):
            # ?since=<unix time> returns only newer rows so the page doesn't refetch 24h every poll
            q = parse_qs(urlparse(self.path).query)
            try:
                since = float(q.get("since", ["0"])[0])
            except ValueError:
                since = 0
            rows = [r for r in list(history) if r["time"] > since]  # copy: sampler thread appends concurrently
            self._send(json.dumps(rows).encode(), "application/json")
        else:
            self.send_error(404)

    def _send(self, body, ctype):
        self.send_response(200)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *args):
        pass  # keep the console quiet


def show(url=None, html=None):
    """Native window via pywebview; blocks until closed. False if pywebview isn't installed."""
    # Linux WebKitGTK renders a blank window on NVIDIA (incl. DGX Spark) with its DMA-BUF renderer
    os.environ.setdefault("WEBKIT_DISABLE_DMABUF_RENDERER", "1")
    try:
        import webview
    except ImportError:
        return False
    webview.create_window("LLM Monitor", url=url, html=html, width=1100, height=820)
    webview.start()
    return True


if __name__ == "__main__":
    url = f"http://localhost:{PORT}"
    try:
        # bound to localhost only; use 0.0.0.0 here if you want to view it from another machine
        server = ThreadingHTTPServer(("127.0.0.1", PORT), Handler)
    except OSError:
        try:  # only reuse the port if it's our monitor, not some other server
            with urllib.request.urlopen(url + "/api/now", timeout=2) as r:
                ours = isinstance(json.load(r), dict)  # other servers 404 here
        except Exception:
            ours = False
        if ours:  # already running: just open another window onto it
            show(url) or open_window(url)
            sys.exit(0)
        msg = f"Port {PORT} is used by another program. Run with another port, e.g.: llm-monitor 8766"
        if not show(html=f"<p style='font:16px sans-serif;padding:20px'>{msg}</p>"):
            input(msg + "\nPress Enter to close...")
        sys.exit(1)
    load_history()
    threading.Thread(target=sampler, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    print(f"LLM monitor: {url}  (history: {CSV_PATH})")
    if not show(url):  # no pywebview (running from source): app-mode browser window, Ctrl+C quits
        open_window(url)
        try:
            threading.Event().wait()
        except KeyboardInterrupt:
            pass
