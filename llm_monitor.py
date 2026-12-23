#!/usr/bin/env python3
"""Local LLM monitor (terminal): system memory, CPU, NVIDIA GPU, and Ollama loaded models.
Works on Linux (incl. DGX Spark), macOS, Windows. Needs: pip install psutil
"""
import glob, ipaddress, json, os, re, shutil, socket, subprocess, sys, threading, time, urllib.request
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


def _opt(argv, name, default=None):
    """Value of a command-line option given as `--x v` or `--x=v`."""
    for i, a in enumerate(argv):
        if a == name and i + 1 < len(argv):
            return argv[i + 1]
        if a.startswith(name + "="):
            return a[len(name) + 1:]
    return default


def parse_llm(argv):
    """Describe a vLLM server / llama.cpp RPC process from its command line, None for anything else.
    shortcut: vLLM on Ray hides its workers from the command line, add Ray's API if you use it."""
    exe = os.path.basename(argv[0]) if argv else ""
    if exe in ("rpc-server", "ggml-rpc-server"):
        return {"engine": "llama.cpp RPC", "name": "RPC worker", "nodes": 1, "rank": 0, "group": None}
    if exe == "llama-server" and _opt(argv, "--rpc"):
        name = _opt(argv, "--alias") or _opt(argv, "--model") or _opt(argv, "-m") or "?"
        return {"engine": "llama.cpp RPC", "name": os.path.basename(name), "nodes": 1, "rank": 0, "group": None}
    for i, a in enumerate(argv[:4]):
        serve = os.path.basename(a) == "vllm" or a == "vllm.entrypoints.cli.main"
        if (serve and argv[i + 1:i + 2] == ["serve"]) or a == "vllm.entrypoints.openai.api_server":
            pos = argv[i + 2] if serve and len(argv) > i + 2 and not argv[i + 2].startswith("-") else None
            nodes, rank = int(_opt(argv, "--nnodes", 1)), int(_opt(argv, "--node-rank", 0))
            host = _opt(argv, "--host", "localhost")
            host = "localhost" if host in ("0.0.0.0", "::") else host
            return {"engine": "vLLM", "name": _opt(argv, "--served-model-name") or _opt(argv, "--model") or pos or "?",
                    "nodes": nodes, "rank": rank,
                    # only the first node serves HTTP
                    "url": f"http://{host}:{_opt(argv, '--port', 8000)}" if rank == 0 else None,
                    # same on every node of one distributed server
                    "group": f"{_opt(argv, '--master-addr')}:{_opt(argv, '--master-port')}" if nodes > 1 else None}
    return None


_tokens = {}  # vLLM url -> (time, generated tokens so far)


def token_total(metrics):
    """Generated tokens so far from vLLM's /metrics text, None when it isn't there."""
    v = [float(l.rsplit(" ", 1)[1]) for l in metrics.splitlines() if re.match(r"vllm:generation_tokens_total[{ ]", l)]
    return sum(v) if v else None


def tok_s(url):
    """Tokens generated per second since the previous call, None when unknown."""
    try:
        with urllib.request.urlopen(url + "/metrics", timeout=1) as r:
            total = token_total(r.read().decode())
    except (OSError, ValueError):
        total = None
    now, prev = time.monotonic(), _tokens.pop(url, None)
    if total is None:
        return None
    _tokens[url] = (now, total)
    if not prev or total < prev[1]:  # first sample, or the server restarted
        return None
    return (total - prev[1]) / (now - prev[0])


def llm_procs():
    """vLLM / llama.cpp RPC processes on this machine with the GPU memory of their process tree."""
    found = []
    for p in psutil.process_iter():
        try:
            d = parse_llm(p.cmdline())
            if d:
                found.append((d, {p.pid} | {c.pid for c in p.children(recursive=True)}))
        except (psutil.Error, OSError, ValueError):
            continue  # process ended or is not ours to read
    if not found:
        return []
    mem = {}
    try:
        out = subprocess.run(["nvidia-smi", "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3).stdout
        for row in out.strip().splitlines():
            pid, used = row.split(",")
            mem[int(pid)] = _num(used) or 0
    except (subprocess.SubprocessError, OSError, ValueError):
        pass
    for d, pids in found:
        d["gpu_gb"] = sum(mem.get(p, 0) for p in pids) / 1024
    rates = {u: tok_s(u) for u in {d.get("url") for d, _ in found} if u}
    for d, _ in found:
        d["tok_s"] = rates.get(d.get("url"))
    # an RPC server that holds no model still keeps a small CUDA context
    return [d for d, _ in found if d["name"] != "RPC worker" or d["gpu_gb"] >= 1]


def merge_llms(nodes):
    """Join the per-machine parts of each distributed model. nodes = [(host, llm_procs())]."""
    merged = {}
    for host, procs in nodes:
        for i, d in enumerate(procs):
            key = (d["name"], d["group"]) if d["group"] else (host, i)
            m = merged.setdefault(key, {"name": d["name"], "engine": d["engine"], "nodes": d["nodes"], "tok_s": None, "parts": {}})
            if d.get("tok_s") is not None:
                m["tok_s"] = d["tok_s"]
            old = m["parts"].get(host)  # a launcher (e.g. `uv run vllm serve`) and its child both match
            if not old or d["gpu_gb"] > old["gpu_gb"]:
                m["parts"][host] = {"host": host, "rank": d["rank"], "gpu_gb": d["gpu_gb"]}
    return [{**m, "parts": sorted(m["parts"].values(), key=lambda p: p["rank"])} for m in merged.values()]


# --- machines linked over ConnectX (DGX Spark stacking) ---
FRESH = 10  # seconds without data before a peer counts as disconnected
_peers = {}  # ip -> {"seen", "error", "stats"}


def peer_addrs():
    """IPs from ~/.ssh/config (NVIDIA Sync writes them) that sit on a ConnectX link that is up.
    Only hosts the user already set up for SSH are contacted."""
    nets, own = [], set()
    addrs = psutil.net_if_addrs() if os.path.isdir("/sys/class/infiniband") else {}
    for path in glob.glob("/sys/class/infiniband/*/device/net/*"):
        try:
            with open(path + "/operstate") as f:
                if f.read().strip() != "up":
                    continue
        except OSError:
            continue
        for a in addrs.get(os.path.basename(path), []):
            if a.family == socket.AF_INET:
                nets.append(ipaddress.ip_network(f"{a.address}/{a.netmask}", strict=False))
                own.add(a.address)
    if not nets:
        return []
    try:
        with open(os.path.expanduser("~/.ssh/config"), encoding="utf-8") as f:
            ips = set(re.findall(r"^\s*host(?:name)?[\s=]+(\d+\.\d+\.\d+\.\d+)\s*$", f.read(), re.I | re.M))
    except OSError:
        return []
    return sorted(ip for ip in ips - own if any(ipaddress.ip_address(ip) in n for n in nets))


def _fresh(p):
    return time.time() - p["seen"] < FRESH


def _duplicate(ip):
    """One cable shows up as two links: True when this host is already streamed over a lower IP."""
    s = _peers[ip]["stats"]
    return bool(s) and any(o < ip and _fresh(p) and p["stats"]["host"] == s["host"] for o, p in list(_peers.items()))


def _watch(ip):
    """Run this very file on the peer over SSH and keep its latest JSON line; nothing is installed there."""
    src = os.path.join(os.path.dirname(os.path.abspath(__file__)), "llm_monitor.py")
    env = dict(os.environ)
    if getattr(sys, "frozen", False):  # PyInstaller points this at its bundled libs, which can break ssh
        env.pop("LD_LIBRARY_PATH", None)
        if "LD_LIBRARY_PATH_ORIG" in env:
            env["LD_LIBRARY_PATH"] = env["LD_LIBRARY_PATH_ORIG"]
    p = _peers[ip]
    while True:
        if ip in peer_addrs() and not _duplicate(ip):
            try:
                with open(src, "rb") as f, subprocess.Popen(
                        ["ssh", "-T", "-oBatchMode=yes", "-oConnectTimeout=5", "-oServerAliveInterval=3",
                         "-oServerAliveCountMax=2", ip, "python3 - --json 2"],
                        stdin=f, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, env=env) as proc:
                    for line in proc.stdout:
                        try:
                            s = json.loads(line)
                            s["host"]
                        except (ValueError, TypeError, KeyError):
                            p["error"] = line.strip() or p["error"]  # ssh / python error text
                            continue
                        p.update(stats=s, seen=time.time(), error="")
                        if _duplicate(ip):
                            proc.terminate()
                            break
            except OSError as e:
                p["error"] = str(e)
        time.sleep(FRESH)


def peers():
    """Latest stats of each linked machine; [] when nothing is linked."""
    rows = []
    for ip in peer_addrs():
        if ip not in _peers:
            _peers[ip] = {"seen": 0, "error": "", "stats": None}
            threading.Thread(target=_watch, args=(ip,), daemon=True).start()
        rows.append((ip, _peers[ip]))
    result = {}
    for ip, p in sorted(rows, key=lambda r: -r[1]["seen"]):
        s = p["stats"] or {}
        result.setdefault(s.get("host", ip), {**s, "host": s.get("host", ip), "addr": ip,
                                              "ok": _fresh(p), "error": p["error"]})
    return sorted(result.values(), key=lambda r: r["host"])


def stats():
    """This machine plus the linked ones."""
    s = node_stats()
    s["peers"] = peers()
    s["llms"] = merge_llms([(n["host"], n["llms"]) for n in [s] + [p for p in s["peers"] if p["ok"]]])
    return s


def node_stats():
    vm, sw = psutil.virtual_memory(), psutil.swap_memory()
    return {"time": time.time(), "host": socket.gethostname(), "llms": llm_procs(), "cpu": psutil.cpu_percent(),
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
    for m in s["llms"]:
        lines.append(f"{m['engine']}  {m['name']}  nodes {len(m['parts'])}/{m['nodes']}"
                     + ("" if m["tok_s"] is None else f"  {m['tok_s']:.1f} tok/s"))
        lines += [f"  {p['host']:<30} {p['gpu_gb']:6.1f} GB GPU" for p in m["parts"]]
    for p in s["peers"]:
        lines.append("")
        if not p["ok"]:
            lines.append(f"{p['host']} ({p['addr']})  no data  {p['error']}")
            continue
        lines.append(f"{p['host']} ({p['addr']})")
        lines.append(f"CPU   {bar(p['cpu'])}")
        lines.append(f"RAM   {bar(p['ram_pct'])}  {p['ram_used_gb']:.1f}/{p['ram_total_gb']:.1f} GB  avail {p['ram_avail_gb']:.1f} GB")
        lines += [f"GPU   {g['name']}  util {g['util']}%  temp {g['temp']}C" for g in p["gpus"] or []]
        lines += [f"  {m['name']:<30} {m['size_gb']:6.1f} GB  (Ollama)" for m in p["models"] or []]
    return "\n".join(lines)


if __name__ == "__main__":
    if sys.argv[1:2] == ["--json"]:  # how a linked machine runs us, see _watch
        psutil.cpu_percent()
        try:
            while True:
                time.sleep(float(sys.argv[2]))
                print(json.dumps(node_stats()), flush=True)
        except OSError:  # the other side hung up
            os._exit(0)
    interval = float(sys.argv[1]) if len(sys.argv) > 1 else 1.0
    os.system("")  # enables ANSI escapes in Windows consoles
    psutil.cpu_percent()  # first call always returns 0; prime it
    try:
        while True:
            print("\033[2J\033[H" + render(stats()), flush=True)  # ANSI clear; works in Win10+ terminals
            time.sleep(interval)
    except KeyboardInterrupt:
        pass
