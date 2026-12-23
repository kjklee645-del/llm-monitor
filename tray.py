#!/usr/bin/env python3
"""Top bar / menu bar / tray indicator: shows RAM / GPU usage.
Linux (GNOME/Ubuntu): sudo apt install gir1.2-ayatanaappindicator3-0.1
macOS menu bar:       pip install rumps        (or double-click tray.command)
Windows tray:         pip install pystray pillow (or double-click tray.bat)
"""
import os, subprocess, sys, threading
from llm_monitor import stats

HERE = os.path.dirname(os.path.abspath(__file__))
INTERVAL = 2  # seconds


def label(s):
    parts = [f"RAM {s['ram_pct']:.0f}%"]
    g = (s["gpus"] or [None])[0]
    if g and g["util"] is not None:
        parts.append(f"GPU {g['util']:.0f}%")
    return "  ".join(parts)


def models_text(s, sep="\n"):
    lines = [f"{m['name']}  {sum(p['gpu_gb'] for p in m['parts']):.1f} GB  ({len(m['parts'])}/{m['nodes']}대)"
             + ("" if m["tok_s"] is None else f"  {m['tok_s']:.1f} tok/s") for m in s["llms"]]
    lines += [f"{m['name']}  {m['size_gb']:.1f} GB" for m in s["models"] or []]
    if not lines:
        return "Ollama 연결 안 됨" if s["models"] is None else "로드된 모델 없음"
    return sep.join(lines)


def open_window(*_):
    # prefer the built native app; fall back to running from source
    mac_app = os.path.join(HERE, "dist", "LLM-Monitor.app")
    if sys.platform == "darwin" and os.path.isdir(mac_app):
        subprocess.Popen(["open", mac_app])
        return
    exe = os.path.join(HERE, "dist", "llm-monitor.exe" if os.name == "nt" else "llm-monitor")
    cmd = [exe] if os.path.isfile(exe) else [sys.executable, os.path.join(HERE, "web.py")]
    subprocess.Popen(cmd, cwd=HERE)


def run_linux():
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("AyatanaAppIndicator3", "0.1")
    from gi.repository import AyatanaAppIndicator3 as AI, GLib, Gtk

    ind = AI.Indicator.new("llm-monitor", "utilities-system-monitor", AI.IndicatorCategory.SYSTEM_SERVICES)
    ind.set_status(AI.IndicatorStatus.ACTIVE)

    menu = Gtk.Menu()
    info = Gtk.MenuItem(label="…")
    info.set_sensitive(False)  # read-only line with loaded models
    open_item = Gtk.MenuItem(label="모니터 창 열기")
    open_item.connect("activate", open_window)
    quit_item = Gtk.MenuItem(label="종료")
    quit_item.connect("activate", lambda _: Gtk.main_quit())
    for item in (info, Gtk.SeparatorMenuItem(), open_item, quit_item):
        menu.append(item)
    menu.show_all()
    ind.set_menu(menu)

    def tick():
        s = stats()
        ind.set_label(label(s), "RAM 100%  GPU 100%")  # 2nd arg: width hint so the bar doesn't jiggle
        info.set_label(models_text(s))
        return True  # keep the timer running

    tick()
    GLib.timeout_add(INTERVAL * 1000, tick)
    Gtk.main()


def run_mac():
    import rumps

    app = rumps.App("LLM Monitor", title="…", quit_button="종료")
    info = rumps.MenuItem("…")  # no callback -> shown greyed out (read-only)
    app.menu = [info, None, rumps.MenuItem("모니터 창 열기", callback=open_window)]

    def tick(_):
        s = stats()
        app.title = label(s)
        info.title = models_text(s, " · ")

    rumps.Timer(tick, INTERVAL).start()
    app.run()


def tray_icon(text):
    """Windows tray icons can't show text, so draw the number into the icon itself."""
    from PIL import Image, ImageDraw, ImageFont
    img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, 63, 63], 12, fill=(32, 32, 36))  # dark tile: readable on light and dark taskbars
    size = 40 if len(text) < 3 else 30
    try:
        font = ImageFont.truetype("arialbd.ttf", size)
    except OSError:
        font = ImageFont.load_default(size)
    d.text((32, 32), text, font=font, fill="white", anchor="mm")
    return img


def run_windows():
    import pystray

    state = {"models": "…"}
    done = threading.Event()

    def quit_app(icon):
        done.set()
        icon.stop()

    icon = pystray.Icon("llm-monitor", tray_icon("…"), "LLM Monitor", menu=pystray.Menu(
        pystray.MenuItem(lambda _: state["models"], None, enabled=False),
        pystray.MenuItem("모니터 창 열기", open_window, default=True),  # default = left/double click
        pystray.MenuItem("종료", quit_app)))

    def loop(icon):
        icon.visible = True
        while not done.is_set():
            s = stats()
            icon.icon = tray_icon(f"{s['ram_pct']:.0f}")  # number in the icon = RAM %
            icon.title = f"LLM Monitor  {label(s)}"  # hover tooltip
            state["models"] = models_text(s, " · ")
            icon.update_menu()
            done.wait(INTERVAL)

    icon.run(setup=loop)


if __name__ == "__main__":
    if sys.platform == "darwin":
        run_mac()
    elif os.name == "nt":
        run_windows()
    else:
        run_linux()
