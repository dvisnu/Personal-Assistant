"""HTTP routes for the web UI. Contract: web/src/api/client.ts (liveApi) and types.ts."""
from __future__ import annotations

import asyncio
import json
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Optional

from fastapi import FastAPI, File, Form, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel

from . import agents
from .config import PLUGINS, REPO, gws
from .drive import ConnectError, Drive
from .finance import Finance
from .hermes import Hermes, HermesError
from .models import Models, ModelsError
from .soon import soon
from .planner import Planner
from .search import Search
from .storage import Storage

storage = Storage()
search = Search()
hermes = Hermes()
drive = Drive()
models = Models(on_embedding=search.reload)
finance = Finance(ask=lambda system, messages: models.ask("finance", system, messages), model=lambda: models.name_of("finance"))
planner = Planner(hermes=hermes, ready=models.ready)
DIST = REPO / "web" / "dist"


def _files_stamp() -> int:
    """Changes when Argus's own files change. start.py compares it, to restart an Argus that is older than its files."""
    files = [*(REPO / "web" / "backend").glob("*.py"), *PLUGINS.glob("*/*.py"), *(REPO / "models").glob("*.py")]
    return int(max(f.stat().st_mtime for f in files))


STAMP = _files_stamp()


@asynccontextmanager
async def lifespan(_app: FastAPI):
    planner.reminders.start()
    planner.jobs.start()
    yield
    planner.reminders.close()
    await planner.jobs.close()
    drive.cancel()  # don't leave a half-finished sign-in waiting
    await hermes.close()


app = FastAPI(title="Argus web UI", docs_url=None, redoc_url=None, openapi_url=None, lifespan=lifespan)

ALLOWED_HOSTS = {"127.0.0.1", "localhost", "[::1]"}
# What answers while models are still missing. Runs too: stopping or answering a running task must always work.
BEFORE_SETUP = ("/api/status", "/api/quit", "/api/models", "/api/runs/")


@app.middleware("http")
async def guard(request: Request, call_next):
    """This server can change your files, and any web page you visit can send requests to
    127.0.0.1. So:
    - Host must be local (stops DNS-rebinding: evil.com resolving to 127.0.0.1);
    - requests a browser marks as coming from another site are refused;
    - anything that changes something needs our X-Argus-Client header, which another site
      can't add without a CORS preflight, and this server answers no preflight.
    """
    if request.url.path.startswith("/api/"):
        host = (request.headers.get("host") or "").rsplit(":", 1)[0]
        if host not in ALLOWED_HOSTS:
            return JSONResponse({"error": "bad host"}, status_code=403)
        if request.headers.get("sec-fetch-site") == "cross-site":
            return JSONResponse({"error": "cross-site request refused"}, status_code=403)
        safe_read = request.method == "GET"
        if not safe_read and request.headers.get("x-argus-client") != "web":
            return JSONResponse({"error": "missing X-Argus-Client header"}, status_code=403)
        if not request.url.path.startswith(BEFORE_SETUP) and not await run(models.ready):
            return JSONResponse({"error": "Finish the Models page first: Argus works once every agent has a model."}, status_code=409)
    return await call_next(request)


def _status_for(exc: Exception) -> int:
    if isinstance(exc, FileNotFoundError):
        return 404
    if isinstance(exc, FileExistsError):
        return 409
    if isinstance(exc, PermissionError):
        return 403
    if isinstance(exc, (ValueError, TypeError)):
        return 400
    return 500


async def errors(_request: Request, exc: Exception):
    status = getattr(exc, "status", None) or _status_for(exc)
    msg = str(exc) or type(exc).__name__
    return JSONResponse({"error": msg[:1].upper() + msg[1:]}, status_code=status)


# Expected refusals (bad path, file exists, Hermes down...) are answers, not server crashes.
for _exc in (ValueError, TypeError, OSError, HermesError, ConnectError, ModelsError, gws.DriveError):
    app.add_exception_handler(_exc, errors)
app.add_exception_handler(Exception, errors)


async def run(fn, *args):
    """File and search work is blocking I/O: keep it off the event loop."""
    return await asyncio.to_thread(fn, *args)


# ---------------------------------------------------------------- status / agents

@app.get("/api/status")
async def status():
    ok = await hermes.healthy()
    return {"mode": "live", "hermes": "connected" if ok else "offline", "model": agents.main_model(), "ready": await run(models.ready), "stamp": STAMP}


@app.post("/api/quit", status_code=204)
async def quit_argus():
    """start.py asks for this after an update. Not while a task is running: it would be cut off."""
    if any(not r.done for r in hermes.runs.values()):
        raise HermesError("Argus is working on something", 409)
    leave = getattr(app.state, "leave", None)
    if leave is None:
        raise HermesError("This Argus can't be stopped from here", 409)
    leave()


@app.get("/api/agents")
async def get_agents():
    return await run(agents.agents)


@app.get("/api/guards")
async def get_guards():
    return await run(agents.guards)


@app.get("/api/skills")
async def get_skills():
    return await run(agents.skills)


# ---------------------------------------------------------------- files

class WriteBody(BaseModel):
    path: str
    content: str
    mode: str = "create"


class PathBody(BaseModel):
    path: str


class MoveBody(BaseModel):
    source: str
    destination: str


class IdBody(BaseModel):
    id: str


@app.get("/api/files/all")
async def all_files():
    return await run(storage.all)


@app.get("/api/files/list")
async def list_folder(folder: str = ""):
    return await run(storage.list, folder)


@app.get("/api/files/read")
async def read_file(path: str):
    return await run(storage.read, path)


@app.post("/api/files/write")
async def write_file(body: WriteBody):
    return await run(storage.write, body.path, body.content, body.mode)


@app.post("/api/files/mkdir")
async def mkdir(body: PathBody):
    return await run(storage.mkdir, body.path)


@app.post("/api/files/move")
async def move(body: MoveBody):
    return await run(storage.move, body.source, body.destination)


@app.post("/api/files/delete")
async def delete(body: PathBody):
    return await run(storage.delete, body.path)


@app.post("/api/files/upload")
async def upload(folder: str = Form(""), files: list[UploadFile] = File(...)):
    data = [(f.filename or "upload", await f.read()) for f in files]
    return await run(storage.upload, folder, data)


@app.get("/api/trash")
async def trash():
    return await run(storage.trash)


@app.post("/api/trash/restore")
async def restore(body: IdBody):
    return await run(storage.restore, body.id)


@app.post("/api/trash/erase", status_code=204)
async def erase(body: IdBody):
    await run(storage.erase, body.id)


# ---------------------------------------------------------------- Google Drive connection

@app.get("/api/drive")
async def drive_status():
    return await run(drive.status)


@app.post("/api/drive/client")
async def drive_client(file: UploadFile = File(...)):
    return await run(drive.register, await file.read(100_000))


@app.post("/api/drive/connect")
async def drive_connect():
    return await run(drive.connect)


@app.post("/api/drive/cancel", status_code=204)
async def drive_cancel():
    await run(drive.cancel, "drive")


@app.post("/api/drive/folders")
async def drive_folders():
    return await run(drive.make_folders)


@app.post("/api/drive/disconnect")
async def drive_disconnect():
    return await run(drive.disconnect)


# Calendar and Gmail share Drive's sign-in, so signing out (/api/drive/disconnect) and the one-time setup are the same.
@app.get("/api/calendar")
async def calendar_status():
    return await run(drive.calendar_status)


@app.post("/api/calendar/connect")
async def calendar_connect():
    return await run(drive.connect, "calendar")


@app.post("/api/calendar/cancel", status_code=204)
async def calendar_cancel():
    await run(drive.cancel, "calendar")


@app.get("/api/gmail")
async def gmail_status():
    return await run(drive.card_status, "gmail")


@app.post("/api/gmail/connect")
async def gmail_connect():
    return await run(drive.connect, "gmail")


@app.post("/api/gmail/cancel", status_code=204)
async def gmail_cancel():
    await run(drive.cancel, "gmail")


# ---------------------------------------------------------------- finance

@app.get("/api/finance")
async def finance_state(month: str = ""):
    return await run(finance.state, month)


@app.get("/api/finance/find")
async def finance_find(q: str):
    return await run(finance.find, q)


@app.post("/api/finance/{action}")
async def finance_do(action: str, body: dict[str, Any]):
    return await run(finance.do, action, body)


# ---------------------------------------------------------------- planner

@app.get("/api/planner")
async def planner_state():
    return await run(planner.state)


@app.get("/api/planner/soon")
async def planner_soon():
    return await run(soon, finance.book)


@app.post("/api/planner/{action}")
async def planner_do(action: str, body: dict[str, Any]):
    return await run(planner.do, action, body)


# ---------------------------------------------------------------- models

class ChoicesBody(BaseModel):
    agents: dict[str, list[str]] = {}
    embedding: Optional[str] = None


class KeyBody(BaseModel):
    key: str = ""  # empty = keep the stored key (AWS: only change the region)
    region: Optional[str] = None  # AWS only


@app.get("/api/models")
async def get_models():
    return await run(models.state)


@app.get("/api/models/costs")
async def get_costs():
    return await run(models.costs.state)


@app.post("/api/models")
async def save_models(body: ChoicesBody):
    return await run(models.save, body.agents, body.embedding)


@app.post("/api/models/test")
async def test_models():
    return await run(models.test)


@app.post("/api/models/keys/{provider}")
async def connect_provider(provider: str, body: KeyBody):
    return await run(models.connect, provider, body.key, body.region)


@app.post("/api/models/keys/{provider}/disconnect")
async def disconnect_provider(provider: str):
    return await run(models.disconnect, provider)


# ---------------------------------------------------------------- search

@app.get("/api/search")
async def do_search(q: str, mode: str = "hybrid"):
    return await run(search.query, q, mode)


@app.get("/api/search/status")
async def search_status():
    return await run(search.status)


@app.post("/api/search/reindex")
async def reindex():
    return await run(search.reindex)


# ---------------------------------------------------------------- chat (through Hermes)

class MessageBody(BaseModel):
    text: str


class ApprovalBody(BaseModel):
    approvalId: str
    choice: str


@app.get("/api/chats")
async def chats():
    return await hermes.list_chats()


@app.post("/api/chats")
async def new_chat():
    return await hermes.create_chat()


@app.get("/api/chats/{chat_id}/messages")
async def history(chat_id: str):
    return await hermes.history(chat_id)


@app.post("/api/chats/{chat_id}/messages")
async def send(chat_id: str, body: MessageBody):
    text = body.text.strip()
    if not text:
        raise ValueError("empty message")
    return {"runId": await hermes.start_run(chat_id, text)}


@app.get("/api/chats/{chat_id}/run")
async def latest_run(chat_id: str):
    return hermes.latest_run(chat_id)


@app.get("/api/runs/{run_id}/events")
async def events(run_id: str, after: int = 0):
    """`after` = how many events the page already has, so a dropped connection resumes where it was."""
    async def stream():
        async for event in hermes.events(run_id, after):
            yield f"data: {json.dumps(event)}\n\n"
    return StreamingResponse(stream(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


@app.post("/api/runs/{run_id}/stop", status_code=204)
async def stop(run_id: str):
    await hermes.stop(run_id)


@app.post("/api/runs/{run_id}/approval", status_code=204)
async def approval(run_id: str, body: ApprovalBody):
    if body.choice not in ("approved", "denied"):
        raise ValueError("choice must be approved or denied")
    await hermes.respond(run_id, body.approvalId, body.choice)


# ---------------------------------------------------------------- the built UI (npm run build)

@app.get("/{path:path}")
async def spa(path: str):
    if path.startswith("api/"):
        return JSONResponse({"error": "not found"}, status_code=404)
    target = (DIST / path).resolve()
    if path and DIST.resolve() in target.parents and target.is_file():
        return FileResponse(target)
    index = DIST / "index.html"
    if index.is_file():
        return FileResponse(index)
    return JSONResponse({"error": "UI not built: run `npm run build` in web/, or use `npm run dev`"}, status_code=404)
