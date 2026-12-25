"""Start Argus: Hermes's gateway (if it isn't running yet), the web page, and the browser.

    start.cmd          (or: .venv\\Scripts\\python scripts\\start.py [--no-browser | --background])

--background: without a window or browser. Windows starts it like this when you sign in, if you switched that on in the
Planner. start.cmd then only opens the page; after an update of Argus it restarts it first.
If you installed Hermes as a Windows service, it's already running and is left alone.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
import webbrowser
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
sys.path[:0] = [str(REPO / "web"), str(REPO / "scripts")]
from backend.config import HERMES_HOME, HERMES_URL, HOST, PORT, REPO  # noqa: E402
from deploy import HERMES  # noqa: E402

PAGE = f"http://{HOST}:{PORT}"
GATEWAY_WAIT = 120
NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
LOG = HERMES_HOME / "logs" / "argus-web.log"


def answers(url: str) -> bool:
    try:
        with urllib.request.urlopen(url, timeout=3) as response:
            return response.status == 200
    except OSError:
        return False


def older_than_its_files() -> bool:
    """The running Argus was started before its files changed."""
    from backend.app import STAMP
    try:
        with urllib.request.urlopen(f"{PAGE}/api/status", timeout=5) as response:
            return json.load(response).get("stamp", STAMP) != STAMP  # one from before this check says nothing: leave it
    except (OSError, ValueError):
        return False


def ask_to_quit() -> bool:
    """False = it is working on something, so it stays."""
    try:
        urllib.request.urlopen(urllib.request.Request(f"{PAGE}/api/quit", data=b"", method="POST", headers={"X-Argus-Client": "web"}), timeout=5).close()
    except OSError:
        return False
    for _ in range(30):
        if not answers(f"{PAGE}/api/status"):
            return True
        time.sleep(0.5)
    return False


def start_gateway(patient: bool = False) -> subprocess.Popen | None:
    """patient: just signed in to Windows, so Hermes's own service may still be starting."""
    deadline = time.monotonic() + (60 if patient else 0)
    while time.monotonic() < deadline and not answers(f"{HERMES_URL}/health"):
        time.sleep(2)
    if answers(f"{HERMES_URL}/health"):
        print("Hermes is already running.")
        return None
    log = HERMES_HOME / "logs" / "argus-gateway.log"
    log.parent.mkdir(parents=True, exist_ok=True)
    print("Starting Hermes (the first time can take a minute)...", flush=True)
    with log.open("w", encoding="utf-8") as out:
        process = subprocess.Popen([HERMES, "gateway", "run"], stdout=out, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW if patient else 0,
                                   env={**os.environ, "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8", "NO_COLOR": "1"})
    deadline = time.monotonic() + GATEWAY_WAIT
    while time.monotonic() < deadline:
        if answers(f"{HERMES_URL}/health"):
            return process
        if process.poll() is not None:
            break
        time.sleep(1)
    stop(process)
    if patient:  # reminders work without Hermes
        print(f"Hermes didn't start. The reason is in {log}")
        return None
    sys.exit(f"Hermes didn't start. The reason is in {log}")


def stop(process: subprocess.Popen | None) -> None:
    """hermes.exe is a launcher: stop the Python it started too."""
    if process and process.poll() is None:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True, creationflags=NO_WINDOW)


def open_when_ready() -> None:
    for _ in range(60):
        if answers(f"{PAGE}/api/status"):
            webbrowser.open(PAGE)
            return
        time.sleep(0.5)


def serve() -> None:
    import uvicorn

    from backend.app import app
    server = uvicorn.Server(uvicorn.Config(app, host=HOST, port=PORT, log_level="warning", timeout_graceful_shutdown=3))
    app.state.leave = lambda: setattr(server, "should_exit", True)
    server.run()


def in_background() -> bool:
    """Starts Argus without a window, if it starts with Windows anyway: then closing this one stops nothing."""
    from backend import autostart
    if not autostart.on():
        return False
    subprocess.Popen(autostart.command(), creationflags=NO_WINDOW | getattr(subprocess, "DETACHED_PROCESS", 0) if os.name == "nt" else 0, close_fds=True)
    print("Starting Argus...", flush=True)
    open_when_ready()
    return True


def main() -> None:
    background = "--background" in sys.argv[1:]
    show = not background and "--no-browser" not in sys.argv[1:]
    if background and (sys.stdout is None or sys.stderr is None):  # no window: write what it says to a file
        LOG.parent.mkdir(parents=True, exist_ok=True)
        sys.stdout = sys.stderr = LOG.open("w", encoding="utf-8", buffering=1)
    if answers(f"{PAGE}/api/status"):
        if not (show and older_than_its_files() and ask_to_quit()):
            print(f"Argus is already running: {PAGE}")
            if show:
                webbrowser.open(PAGE)
            return
        print("Argus was updated: starting the new version.", flush=True)
    if show and in_background():
        return
    gateway: list = []  # in the background, reminders and the page don't wait for Hermes
    if background:
        threading.Thread(target=lambda: gateway.append(start_gateway(patient=True)), daemon=True).start()
    else:
        gateway.append(start_gateway())
    try:
        print(f"\nArgus: {PAGE}\nKeep this window open. To stop Argus, press Ctrl+C or close it.\n", flush=True)
        if show:
            threading.Thread(target=open_when_ready, daemon=True).start()
        serve()
    except KeyboardInterrupt:
        pass
    finally:
        for process in gateway:
            stop(process)


if __name__ == "__main__":
    main()
