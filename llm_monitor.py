#!/usr/bin/env python3
"""Local LLM monitor (terminal): system memory, CPU, NVIDIA GPU, and Ollama loaded models.
Works on Linux (incl. DGX Spark), macOS, Windows. Needs: pip install psutil
"""
import json, os, shutil, subprocess, sys, time, urllib.request
import psutil

OLLAMA = os.environ.get("OLLAMA_HOST", "http://localhost:11434")
if not OLLAMA.startswith("http"):
    OLLAMA = "http://" + OLLAMA
GB = 1024 ** 3


def _num(s):
    try:
        return float(s)
    except ValueError:
        return None  # nvidia-smi prints "[N/A]" for unsupported fields


def gpus():
    """List of NVIDIA GPUs, [] when none (macOS / no NVIDIA), None when nvidia-smi fails."""
    if not shutil.which("nvidia-smi"):
        return []
    try:
        out = subprocess.run(
            ["nvidia-smi", "--query-gpu=name,memory.used,memory.total,utilization.gpu,temperature.gpu",
             "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=3).stdout
    except (subprocess.SubprocessError, OSError):
        return None
    result = []
    for row in out.strip().splitlines():
        name, used, total, util, temp = [c.strip() for c in row.split(",")]
        used, total = _num(used), _num(total)
        result.append({"name": name, "util": _num(util), "temp": _num(temp),
                       # DGX Spark (GB10) reports memory as N/A: memory is unified, see RAM
                       "mem_used_gb": used / 1024 if used is not None else None,
                       "mem_total_gb": total / 1024 if total is not None else None})
    return result


def ollama_models():
    """Loaded models, or None when Ollama is not reachable."""
    try:
        with urllib.request.urlopen(OLLAMA + "/api/ps", timeout=2) as r:
            models = json.load(r).get("models", [])
    except Exception:
        return None
    return [{"name": m["name"], "size_gb": m.get("size", 0) / GB,
             "gpu_pct": 100 * m.get("size_vram", 0) / m["size"] if m.get("size") else 0,
             "ctx": m.get("context_length")} for m in models]


def stats():
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    return {"time": time.time(), "cpu": psutil.cpu_percent(),
            "ram_pct": vm.percent, "ram_used_gb": vm.used / GB, "ram_total_gb": vm.total / GB,
            "ram_avail_gb": vm.available / GB,
            "swap_pct": sw.percent, "swap_used_gb": sw.used / GB, "swap_total_gb": sw.total / GB,
            "gpus": gpus(), "models": ollama_models()}


def bar(pct, width=30):
    n = int(width * pct / 100)
    return "[" + "#" * n + "-" * (width - n) + f"] {pct:5.1f}%"


def render(s):
    lines = [
        time.strftime("%H:%M:%S", time.localtime(s["time"])) + "   (Ctrl+C to quit)",
        f"CPU   {bar(s['cpu'])}",
        f"RAM   {bar(s['ram_pct'])}  {s['ram_used_gb']:.1f}/{s['ram_total_gb']:.1f} GB  avail {s['ram_avail_gb']:.1f} GB",
        f"Swap  {bar(s['swap_pct'])}  {s['swap_used_gb']:.1f}/{s['swap_total_gb']:.1f} GB",
    ]
    if s["gpus"] is None:
        lines.append("GPU   nvidia-smi failed")
    for g in s["gpus"] or []:
        mem = f"{g['mem_used_gb']:.1f}/{g['mem_total_gb']:.1f} GB" if g["mem_used_gb"] is not None else "unified (see RAM)"
        lines.append(f"GPU   {g['name']}  util {g['util']}%  temp {g['temp']}C  mem {mem}")
    lines.append("")
    if s["models"] is None:
        lines.append("Ollama  not reachable at " + OLLAMA)
    elif not s["models"]:
        lines.append("Ollama  no models loaded")
    else:
        lines.append("Ollama loaded models:")
        for m in s["models"]:
            lines.append(f"  {m['name']:<30} {m['size_gb']:6.1f} GB  ({m['gpu_pct']:.0f}% GPU)  ctx {m['ctx'] or '?'}")
    return "\n".join(lines)


if __name__ == "__main__":
    interval = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    os.system("")  # enables ANSI escapes in Windows consoles
    psutil.cpu_percent()  # first call always returns 0; prime it
    try:
        while True:
            print("\033[2J\033[H" + render(stats()), flush=True)  # ANSI clear; works in Win10+ terminals
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
