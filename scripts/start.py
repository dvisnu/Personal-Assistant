"""Start Argus: Hermes's gateway (if it isn't running yet), the web page, and the browser.

    start.cmd          (or: .venv\\Scripts\\python scripts\\start.py [--no-browser])

If you installed Hermes as a Windows service, it's already running and is left alone.
"""
from __future__ import annotations

import os
import subprocess
import sys
import threading
import time
import urllib.request
import webbrowser
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "web"), str(REPO / "scripts")]
from backend.config import HERMES_HOME, HERMES_URL, HOST, PORT, REPO  # noqa: E402
from deploy import HERMES  # noqa: E402

PAGE = f"http://{HOST}:{PORT}"
GATEWAY_WAIT = 120


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def start_gateway() -> subprocess.Popen | None:
    if answers(f"{HERMES_URL}/health"):
        print("Hermes is already running.")
        return None
    log = HERMES_HOME / "logs" / "argus-gateway.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    print("Starting Hermes (the first time can take a minute)...", flush=True)
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen([HERMES, "gateway", "run"], stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                                   env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"})
    deadline = time.monotonic() + GATEWAY_WAIT
    while time.monotonic() < deadline:
        if answers(f"{HERMES_URL}/health"):
            return process
        if process.poll() is not None:
            break
        time.sleep(1)
    stop(process)
    sys.exit(f"Hermes didn't start. The reason is in {log}")


def stop(process: subprocess.Popen | None) -> None:
    """hermes.exe is a launcher: stop the Python it started too."""
    if process and process.poll() is None:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)


def open_when_ready() -> None:
    for _ in range(60):
        if answers(f"{PAGE}/api/status"):
            webbrowser.open(PAGE)
            return
        time.sleep(0.5)


def main() -> None:
    show = "--no-browser" not in sys.argv[1:]
    if answers(f"{PAGE}/api/status"):
        print(f"Argus is already running: {PAGE}")
        if show:
            webbrowser.open(PAGE)
        return
    gateway = start_gateway()
    try:
        print(f"\nArgus: {PAGE}\nKeep this window open. To stop Argus, press Ctrl+C or close it.\n", flush=True)
        if show:
            threading.Thread(target=open_when_ready, daemon=True).start()
        import uvicorn
        uvicorn.run("backend.app:app", host=HOST, port=PORT, log_level="warning")
    except KeyboardInterrupt:
        pass
    finally:
        stop(gateway)


if __name__ == "__main__":
    main()
