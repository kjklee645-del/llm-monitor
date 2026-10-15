# LLM Monitor

Ollama 같은 로컬 LLM을 돌릴 때 메모리 · CPU · GPU와 로드된 모델을 보여주는 모니터.
Linux(DGX Spark 포함) · macOS · Windows 지원.

## 실행

| 방법 | 명령 |
|---|---|
| 터미널 | `python3 llm_monitor.py` |
| 프로그램 창 (그래프, 24시간 기록) | `python3 web.py` → http://localhost:8765 |
| 상단바 / 메뉴바 / 트레이 | Linux `python3 tray.py` · Mac `tray.command` · Windows `tray.bat` |
| 더블클릭 실행 | Mac `start.command` · Windows `start.bat` |

필요: Python 3, `pip install psutil` (창은 `pywebview` 있으면 네이티브 창, 없으면 Chrome/Edge 앱 창).
Linux 상단바: `sudo apt install gir1.2-ayatanaappindicator3-0.1`

## 실행파일 빌드 (PyInstaller)

각 OS에서: `./build.sh` (Linux/Mac) 또는 `build.bat` (Windows) → `dist/`.
Linux는 `sudo apt install python3-gi gir1.2-webkit2-4.1` 필요.

기록은 `history.csv` (소스 실행) 또는 `~/.llm-monitor/history.csv` (실행파일)에 저장.
