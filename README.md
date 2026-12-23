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

## 2대 연결 (DGX Spark, ConnectX-7)

연결된 장비를 자동으로 찾아 그 장비의 RAM · CPU · GPU와, 두 대에 나눠 실행 중인 vLLM 모델(`--nnodes`)을 함께 표시.
조건: ConnectX 링크의 IP가 `~/.ssh/config`에 있고 (NVIDIA Sync가 등록) 비밀번호 없이 SSH 접속 가능, 상대 장비에 `python3`와 `psutil`.
상대 장비에 설치할 것은 없음. 그래프에서 상대 장비는 점선. tok/s는 vLLM의 `/metrics`에서 읽음 (Ollama는 제공하지 않음).

## 실행파일 빌드 (PyInstaller)

각 OS에서: `./build.sh` (Linux/Mac) 또는 `build.bat` (Windows) → `dist/`.
Linux는 `sudo apt install python3-gi gir1.2-webkit2-4.1` 필요.

기록은 `history.csv` (소스 실행) 또는 `~/.llm-monitor/history.csv` (실행파일)에 저장.
상대 장비와 tok/s 기록은 같은 폴더의 `history_extra.jsonl`.
