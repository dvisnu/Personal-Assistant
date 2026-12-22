"""Argus web UI backend.

    .venv\\Scripts\\python web\\server.py          # API on http://127.0.0.1:8765
    cd web; npm run dev                           # UI on http://127.0.0.1:5173 (proxies /api here)

Or build the UI once (cd web; npm run build) and open http://127.0.0.1:8765 directly.
Listens on 127.0.0.1 only: nothing on your network can reach it.
"""
from __future__ import annotations

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import uvicorn  # noqa: E402

from backend.config import HOST, PORT  # noqa: E402

if __name__ == "__main__":
    uvicorn.run("backend.app:app", host=HOST, port=PORT, log_level="info")
