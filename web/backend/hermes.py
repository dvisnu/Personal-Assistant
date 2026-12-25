"""Chat through Hermes's API server (gateway platform `api_server`, 127.0.0.1:8642).

The browser never talks to Hermes: this module holds API_SERVER_KEY, starts runs, reads
Hermes's event stream and translates it into the UI's RunEvent types (web/src/api/types.ts).

Hermes events used:  tool.started / tool.completed (Argus's own tool calls, incl. delegate_task),
subagent.start / subagent.complete (a specialist's lifecycle), approval.request,
message.delta, run.completed / run.failed / run.cancelled / run.interrupted.
A specialist's own tool calls are NOT streamed by Hermes (by design: "UI noise").
"""
from __future__ import annotations

import asyncio
import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, AsyncIterator, Optional

import httpx

from .config import HERMES_URL, secret

SPECIALISTS = ("research", "knowledge", "files", "news", "weather", "drive", "calendar", "email", "finance")
CITATION = re.compile(r"((?:[\w.-]+/)*[\w.-]+\.(?:md|txt|docx|pdf)):(\d+)(?:-\d+)?")
KEEP_RUNS = 50  # finished runs kept in memory, for pages that reload
REPORT_LINE = re.compile(r"^\s*(?:[-*]\s*)?(Done|Not done|Undo)\s*:\s*(.+)$", re.I)


class HermesError(RuntimeError):
    def __init__(self, message: str, status: int = 502):
        super().__init__(message)
        self.status = status


@dataclass
class Run:
    run_id: str
    chat_id: str
    text: str = ""                       # the message that started it
    events: list[dict] = field(default_factory=list)
    changed: asyncio.Event = field(default_factory=asyncio.Event)
    done: bool = False
    agent: Optional[str] = None          # the specialist currently working (from delegate_task)
    delegated: Optional[str] = None      # last specialist used in this run
    started_at: float = field(default_factory=time.time)
    open_steps: dict[str, str] = field(default_factory=dict)  # hermes tool_call_id -> our step id
    approvals: dict[str, dict] = field(default_factory=dict)   # our approval id -> hermes event
    watch: Optional[asyncio.Task] = None   # polls the specialist's child session while it works
    team: list[str] = field(default_factory=list)      # every specialist of the current delegate_task
    children: list[str] = field(default_factory=list)  # their session ids
    child_seen: set = field(default_factory=set)
    child_steps: dict[str, str] = field(default_factory=dict)  # child tool_call_id -> our step id
    summaries: list[str] = field(default_factory=list)        # specialists' own final answers

    def emit(self, event: dict) -> None:
        self.events.append(event)
        self.changed.set()


def _profile_from(preview: str) -> Optional[str]:
    m = re.search(rf"profile['\"]?\s*[=:]\s*['\"]?({'|'.join(SPECIALISTS)})\b", preview or "")
    if m:
        return m.group(1)
    for name in SPECIALISTS:
        if re.search(rf"\b{name}\b", preview or ""):
            return name
    return None


def _profiles(arguments) -> list[str]:
    """Every specialist named in a delegate_task call, in order ("ask everything" names two)."""
    try:
        args = json.loads(arguments) if isinstance(arguments, str) else arguments or {}
        tasks = args.get("tasks") or [args]
        names = [t.get("profile") for t in tasks if isinstance(t, dict)]
    except (ValueError, AttributeError):
        names = [_profile_from(str(arguments))]
    return list(dict.fromkeys(n for n in names if n))


# Two specialists at work: whose step is this? Their tools have different prefixes.
_TOOL_OWNER = {"kb_": "knowledge", "fs_": "files", "drive_": "drive", "calendar_": "calendar", "mail_": "email", "money_": "finance", "news_": "news", "weather_": "weather"}


def _owner(tool: str, default: str) -> str:
    return next((agent for prefix, agent in _TOOL_OWNER.items() if tool.startswith(prefix)), default)


def split_report(text: str) -> tuple[str, Optional[dict]]:
    """The files agent ends with Done:/Not done:/Undo: lines (its SOUL). Lift them into a report."""
    done, not_done, undo, rest = [], [], None, []
    for line in text.splitlines():
        m = REPORT_LINE.match(line)
        if not m:
            rest.append(line)
            continue
        kind, value = m.group(1).lower(), m.group(2).strip()
        if kind == "done":
            done.append(value)
        elif kind == "not done":
            not_done.append(value)
        else:
            undo = value
    if not (done or not_done or undo):
        return text, None
    report: dict[str, Any] = {"done": done, "notDone": not_done}
    if undo:
        report["undo"] = undo
    return "\n".join(rest).strip(), report


def citations(text: str) -> list[dict]:
    seen, out = set(), []
    for m in CITATION.finditer(text):
        key = (m.group(1), int(m.group(2)))
        if key not in seen:
            seen.add(key)
            out.append({"path": key[0], "line": key[1]})
    return out[:8]


# How plugins/file-ops words its two questions (fs.py, approval_request).
FILE_CHANGE = re.compile(r"(move (file|folder) '.*to the trash|replace the contents of ')", re.I | re.S)
SCRIPT = re.compile(r"^execute_code <<'PY'\n(.*)\nPY$", re.S)
MAX_CODE = 20_000


def _run_shape(ev: dict, agent: str, desc: str) -> dict:
    command = str(ev.get("command") or "")
    script = SCRIPT.match(command)
    is_script = bool(script) or str(ev.get("pattern_key") or "") == "execute_code"
    code = script.group(1) if script else command
    detail = ("A script can read, change or delete files on this computer. Approve only if you can see why it's needed."
              if is_script else f"Hermes stopped this command to ask you first. Reason: {desc or 'none given'}")
    if len(code) > MAX_CODE:
        detail += f" WARNING: only the first {MAX_CODE:,} of {len(code):,} characters are shown."
    if not code:
        detail += " WARNING: Hermes didn't say what it contains."
    return {
        "id": str(ev.get("request_id") or ev.get("prompt_id") or ev.get("approval_id") or uuid.uuid4().hex[:12]),
        "agent": agent, "action": "run", "path": "a Python script" if is_script else "a command",
        "detail": detail, "code": code[:MAX_CODE],
    }


# How plugins/google-calendar/changes.py starts its cards, and its line about who gets an email.
CALENDAR = re.compile(r"(add|change|delete|answer (?:YES|NO|MAYBE)) (?:to|in|from) your Google Calendar: '([^']+)'")
EMAILS = re.compile(r"^Google will email .+$", re.M)


def _calendar_shape(ev: dict, desc: str, m: re.Match) -> dict:
    mail = EMAILS.search(desc)
    detail = EMAILS.sub("", desc[m.end():]).strip()
    return {
        "id": str(ev.get("request_id") or ev.get("prompt_id") or ev.get("approval_id") or uuid.uuid4().hex[:12]),
        "agent": "calendar", "action": m.group(1), "path": m.group(2), "detail": re.sub(r"\n{2,}", "\n", detail),
        **({"warning": mail.group(0)} if mail else {}),
    }


# How plugins/google-mail/changes.py starts its cards. The email itself comes last, after TEXT_MARK, so
# nothing written in it can pose as one of our own lines.
MAIL = re.compile(r"(send|save as a draft|sort|add a rule) (?:from|in) your Gmail: '([^'\n]*)'\n")
MAIL_WARNING = re.compile(r"^Gmail will send this to .+$", re.M)
TEXT_MARK = "\nText:\n"


def _mail_shape(ev: dict, desc: str, m: re.Match) -> dict:
    head, _, text = desc[m.end() - 1:].partition(TEXT_MARK)
    mail = MAIL_WARNING.search(head)
    detail = re.sub(r"\n{2,}", "\n", MAIL_WARNING.sub("", head)).strip()
    # Hermes writes joiners (needed by emoji and Indian scripts) as codes: show the real character.
    text = text.replace("\\u200d", "\u200d").replace("\\u200c", "\u200c")
    if len(text) > MAX_CODE:
        detail += f" WARNING: only the first {MAX_CODE:,} of {len(text):,} characters are shown."
    return {
        "id": str(ev.get("request_id") or ev.get("prompt_id") or ev.get("approval_id") or uuid.uuid4().hex[:12]),
        "agent": "email", "action": m.group(1), "path": m.group(2), "detail": detail,
        **({"code": text[:MAX_CODE]} if text else {}), **({"warning": mail.group(0)} if mail else {}),
    }


# How plugins/finance words its questions (__init__.py, _card).
FINANCE = re.compile(r"(delete|change|add) (?:from|in|to) your finance notebook: '([^'\n]*)'\n")


# How plugins/planner words its question about a job (jobs.py, describe). The text comes last, after its mark.
JOB = re.compile(r"(schedule|change|run now) in your Planner: '([^\n]*)'\n")
JOB_OUTSIDE = re.compile(r"^Sends to these addresses without asking again: .+$", re.M)
JOB_TEXT = re.compile(r"\n(Text|Example):\n")


def _job_shape(ev: dict, desc: str, m: re.Match) -> dict:
    mark = JOB_TEXT.search(desc, m.end() - 1)
    head, text = (desc[m.end():mark.start()], desc[mark.end():]) if mark else (desc[m.end():], "")
    outside = JOB_OUTSIDE.search(head)
    text = text.replace("\\u200d", "\u200d").replace("\\u200c", "\u200c")
    return {
        "id": str(ev.get("request_id") or ev.get("prompt_id") or ev.get("approval_id") or uuid.uuid4().hex[:12]),
        "agent": "argus", "action": m.group(1), "path": m.group(2), "detail": re.sub(r"\n{2,}", "\n", JOB_OUTSIDE.sub("", head)).strip(),
        **({"code": text[:MAX_CODE], "codeLabel": "Example, made just now" if mark.group(1) == "Example" else "The text"} if text else {}),
        **({"warning": outside.group(0)} if outside else {}),
    }


def _approval_shape(ev: dict, agent: str) -> dict:
    desc = str(ev.get("description") or ev.get("command") or "")
    job = JOB.match(desc)
    if job:
        return _job_shape(ev, desc, job)
    finance = FINANCE.match(desc)
    if finance:
        return {
            "id": str(ev.get("request_id") or ev.get("prompt_id") or ev.get("approval_id") or uuid.uuid4().hex[:12]),
            "agent": "finance", "action": finance.group(1), "path": finance.group(2), "detail": desc[finance.end():].strip(),
        }
    mail = MAIL.match(desc)
    if mail:
        return _mail_shape(ev, desc, mail)
    calendar = CALENDAR.match(desc)
    if calendar:
        return _calendar_shape(ev, desc, calendar)
    # By how the text STARTS (plugins/drive writes it): a file name can contain anything.
    drive = re.match(r"(create|move to the trash|restore from the trash|rename and move|rename|move|copy|edit|back up)\b[^':]*your Google Drive(?:: '([^']+)')?", desc, re.I)
    if drive:
        verb = drive.group(1).lower()
        action = {"move to the trash": "delete", "restore from the trash": "restore"}.get(verb, verb)
        return {
            "id": str(ev.get("request_id") or ev.get("prompt_id") or ev.get("approval_id") or uuid.uuid4().hex[:12]),
            "agent": "drive", "action": action, "path": drive.group(2) or "Google Drive", "detail": desc[:1].upper() + desc[1:],
        }
    if not FILE_CHANGE.match(desc):  # a script or a shell command: show what it is, and all of it
        return _run_shape(ev, agent, desc)
    action = "overwrite" if desc.lower().startswith("replace") else "delete"
    path_m = re.search(r"'([^']+)'", desc)
    return {
        "id": str(ev.get("request_id") or ev.get("prompt_id") or ev.get("approval_id") or uuid.uuid4().hex[:12]),
        "agent": agent, "action": action, "path": path_m.group(1) if path_m else desc[:120],
        "detail": desc[:1].upper() + desc[1:] if desc else "Hermes asks for your approval.",
    }


class Hermes:
    def __init__(self, base: str = HERMES_URL):
        self.base = base.rstrip("/")
        self._client: Optional[httpx.AsyncClient] = None
        self.runs: dict[str, Run] = {}

    # ---------------------------------------------------------------- plumbing

    @property
    def client(self) -> httpx.AsyncClient:
        if self._client is None:
            key = secret("API_SERVER_KEY")
            headers = {"Authorization": f"Bearer {key}"} if key else {}
            self._client = httpx.AsyncClient(base_url=self.base, headers=headers, timeout=httpx.Timeout(30, read=None))
        return self._client

    async def close(self):
        if self._client is not None:
            await self._client.aclose()

    async def _json(self, method: str, url: str, **kw) -> Any:
        if not secret("API_SERVER_KEY"):
            raise HermesError("Hermes's API server isn't set up: API_SERVER_KEY is missing from Hermes's .env", 503)
        try:
            r = await self.client.request(method, url, **kw)
        except httpx.ConnectError:
            raise HermesError("Hermes isn't running: start the gateway (hermes gateway start)", 503)
        if r.status_code >= 400:
            try:
                err = r.json().get("error")
                msg = err.get("message") if isinstance(err, dict) else err
            except Exception:
                msg = r.text[:200]
            raise HermesError(f"Hermes said: {msg or r.status_code}", 502 if r.status_code >= 500 else 409 if r.status_code == 409 else 400)
        return r.json() if r.content else None

    async def healthy(self) -> bool:
        try:
            r = await self.client.get("/health", timeout=2)
            return r.status_code == 200
        except Exception:
            return False

    # ---------------------------------------------------------------- chats = Hermes sessions

    @staticmethod
    def _summary(s: dict) -> dict:
        updated = s.get("last_active") or s.get("updated_at") or s.get("ended_at") or s.get("started_at") or s.get("created_at")
        if isinstance(updated, (int, float)):
            updated = datetime.fromtimestamp(updated).isoformat(timespec="seconds")
        return {"id": s.get("id") or s.get("session_id"), "title": s.get("title") or s.get("preview") or "New chat",
                "updated": updated or datetime.now().isoformat(timespec="seconds")}

    async def list_chats(self) -> list[dict]:
        data = await self._json("GET", "/api/sessions", params={"limit": 40, "source": "api_server"})
        items = data.get("sessions", data.get("data", [])) if isinstance(data, dict) else data
        chats = [self._summary(s) for s in items or [] if s.get("id") or s.get("session_id")]
        return sorted(chats, key=lambda c: c["updated"], reverse=True)

    async def create_chat(self, hidden: bool = False) -> dict:
        """hidden: not in the list of chats (scheduled jobs)."""
        data = await self._json("POST", "/api/sessions", json={})  # titles must be unique: set on first message
        s = data.get("session", data) if isinstance(data, dict) else {}
        if hidden:
            await self._json("PATCH", f"/api/sessions/{s.get('id') or s.get('session_id')}", json={"hidden": True})
        return self._summary(s)

    async def history(self, chat_id: str) -> list[dict]:
        data = await self._json("GET", f"/api/sessions/{chat_id}/messages")
        items = data.get("messages", data.get("data", [])) if isinstance(data, dict) else data
        out: list[dict] = []
        pending_agent: Optional[str] = None
        pending_also: list[str] = []
        for i, m in enumerate(items or []):
            role = m.get("role")
            content = m.get("content")
            if isinstance(content, list):
                content = "".join(p.get("text", "") for p in content if isinstance(p, dict))
            content = (content or "").strip()
            at = m.get("timestamp") or m.get("created_at") or datetime.now().isoformat()
            if isinstance(at, (int, float)):
                at = datetime.fromtimestamp(at).isoformat(timespec="seconds")
            mid = str(m.get("id") or i)
            if role == "user" and content:
                out.append({"id": f"u{mid}", "role": "user", "text": content, "at": at})
                pending_agent, pending_also = None, []
            elif role == "assistant":
                for call in m.get("tool_calls") or []:
                    fn = (call.get("function") or {}) if isinstance(call, dict) else {}
                    if fn.get("name") == "delegate_task":
                        for name in _profiles(fn.get("arguments")):
                            if pending_agent is None:
                                pending_agent = name
                            elif name != pending_agent and name not in pending_also:
                                pending_also.append(name)
                if content:
                    msg: dict[str, Any] = {"id": f"a{mid}", "role": "assistant", "status": "done", "at": at}
                    text, report = split_report(content) if pending_agent == "files" else (content, None)
                    msg["text"] = text
                    if report:
                        msg["report"] = report
                    cites = citations(content)
                    if cites:
                        msg["citations"] = cites
                    if pending_agent:
                        msg["delegation"] = {"agent": pending_agent, "also": pending_also, "steps": 0, "status": "done"}
                    out.append(msg)
        return out

    # ---------------------------------------------------------------- runs

    async def start_run(self, chat_id: str, text: str, title: str = "") -> str:
        data = await self._json("POST", "/v1/runs", json={"input": text, "session_id": chat_id},
                                headers={"Idempotency-Key": uuid.uuid4().hex})
        run_id = data.get("run_id") or data.get("id")
        run = Run(run_id=run_id, chat_id=chat_id, text=text)
        self.runs[run_id] = run
        for old in [r.run_id for r in self.runs.values() if r.done][:-KEEP_RUNS]:
            del self.runs[old]
        asyncio.create_task(self._pump(run))
        # name the chat after its first message, like the demo does
        asyncio.create_task(self._title(chat_id, title or text))
        return run_id

    async def _title(self, chat_id: str, text: str):
        try:
            s = await self._json("GET", f"/api/sessions/{chat_id}")
            s = s.get("session", s) if isinstance(s, dict) else {}
            if not s.get("title") or s.get("title") == "New chat":
                base = text if len(text) <= 42 else text[:40].rstrip() + "…"
                for n in range(1, 6):  # Hermes refuses a title another session already has
                    try:
                        title = base if n == 1 else f"{base} ({n})"
                        await self._json("PATCH", f"/api/sessions/{chat_id}", json={"title": title})
                        break
                    except HermesError:
                        continue
        except Exception:
            pass

    async def _pump(self, run: Run) -> None:
        """Read Hermes's SSE stream for this run and translate every event."""
        try:
            async with self.client.stream("GET", f"/v1/runs/{run.run_id}/events") as r:
                if r.status_code >= 400:
                    raise HermesError(f"event stream refused ({r.status_code})")
                data_lines: list[str] = []
                async for line in r.aiter_lines():
                    if line.startswith(":"):
                        continue  # keepalive comment
                    if line.startswith("data:"):
                        data_lines.append(line[5:].lstrip())
                        continue
                    if line == "" and data_lines:
                        raw = "\n".join(data_lines)
                        data_lines = []
                        try:
                            event = json.loads(raw)
                        except json.JSONDecodeError:
                            continue
                        await self._handle(run, event)
                        if run.done:
                            return
            if not run.done:
                await self._finish_from_status(run)
        except Exception as exc:  # network drop, gateway restart, ...
            if not run.done:
                run.emit({"type": "run.failed", "error": str(exc) or type(exc).__name__})
                run.done = True

    async def _finish_from_status(self, run: Run) -> None:
        try:
            s = await self._json("GET", f"/v1/runs/{run.run_id}")
            if s.get("status") == "completed":
                self._complete(run, s.get("output") or "")
                return
            run.emit({"type": "run.failed", "error": s.get("error") or f"run ended: {s.get('status')}"})
        except Exception as exc:
            run.emit({"type": "run.failed", "error": str(exc)})
        run.done = True

    def _complete(self, run: Run, output: str) -> None:
        text, report = split_report(output) if run.delegated == "files" else (output, None)
        if run.delegated == "files" and report is None:
            # Argus didn't repeat the Done/Undo lines: take them from the files agent itself
            for summary in reversed(run.summaries):
                _, report = split_report(summary)
                if report:
                    break
        event: dict[str, Any] = {"type": "run.completed", "text": text}
        if report:
            event["report"] = report
        cites = citations(output) or citations("\n".join(run.summaries))
        if cites:
            event["citations"] = cites
        run.emit(event)
        run.done = True

    watch_children = True  # tests switch this off (no Hermes to poll)

    async def _handle(self, run: Run, ev: dict) -> None:
        name = ev.get("event") or ev.get("type") or ""
        if name in ("tool.completed", "tool.failed") and ev.get("tool") == "delegate_task" and run.watch:
            run.watch.cancel()
            run.watch = None
            await self._finish_delegation(run, str(ev.get("tool_call_id") or ""), ev)
        self._translate(run, ev)
        if name == "tool.started" and ev.get("tool") == "delegate_task" and self.watch_children:
            run.team, run.children, run.child_seen, run.child_steps = [], [], set(), {}
            run.watch = asyncio.create_task(self._watch_delegation(run, str(ev.get("tool_call_id") or ""), time.time()))

    async def _parent_call(self, run: Run, call_id: str) -> tuple[Optional[dict], Optional[dict]]:
        """(arguments of this delegate_task call, its tool result) from the chat transcript."""
        data = await self._json("GET", f"/api/sessions/{run.chat_id}/messages")
        args, result = None, None
        for m in (data.get("data") if isinstance(data, dict) else data) or []:
            for call in m.get("tool_calls") or []:
                if call.get("id") == call_id or call.get("call_id") == call_id:
                    try:
                        args = json.loads((call.get("function") or {}).get("arguments") or "{}")
                    except json.JSONDecodeError:
                        args = {}
            if m.get("role") == "tool" and m.get("tool_call_id") == call_id:
                try:
                    result = json.loads(m.get("content") or "{}")
                except json.JSONDecodeError:
                    result = {"results": [{"summary": m.get("content")}]}
        return args, result

    async def _poll_child(self, run: Run, since: float) -> None:
        if len(run.children) < max(1, len(run.team)):
            data = await self._json("GET", "/api/sessions", params={"limit": 20, "include_children": "true"})
            kids = [x for x in data.get("data", []) if x.get("parent_session_id") == run.chat_id
                    and (x.get("started_at") or 0) >= since - 2]
            newest = sorted(kids, key=lambda x: x.get("started_at") or 0)[-max(1, len(run.team)):]
            run.children += [k["id"] for k in newest if k["id"] not in run.children]
        for child in list(run.children):
            await self._poll_steps(run, child)

    async def _poll_steps(self, run: Run, child: str) -> None:
        data = await self._json("GET", f"/api/sessions/{child}/messages")
        agent = run.agent or "argus"
        for m in data.get("data", []):
            for call in m.get("tool_calls") or []:
                cid = call.get("id") or call.get("call_id")
                if cid and cid not in run.child_seen:
                    run.child_seen.add(cid)
                    fn = call.get("function") or {}
                    step_id = uuid.uuid4().hex[:10]
                    run.child_steps[cid] = step_id
                    preview = fn.get("arguments") or ""
                    try:
                        a = json.loads(preview)
                        preview = " ".join(str(v) for v in a.values() if isinstance(v, (str, int)))
                    except Exception:
                        pass
                    run.emit({"type": "tool.started", "step": {"id": step_id, "agent": _owner(fn.get("name") or "", agent), "tool": fn.get("name") or "tool",
                                                                 "preview": str(preview)[:160], "status": "running"}})
            if m.get("role") == "tool" and m.get("tool_call_id") in run.child_steps:
                step_id = run.child_steps.pop(m["tool_call_id"])
                content = str(m.get("content") or "")
                err = content.startswith("BLOCKED") or content.lstrip().startswith('{"error"')
                run.emit({"type": "tool.completed", "stepId": step_id, "status": "error" if err else "done", "durationMs": 0})

    async def _watch_delegation(self, run: Run, call_id: str, since: float) -> None:
        try:
            while True:
                if not run.team:
                    args, _ = await self._parent_call(run, call_id)
                    run.team = _profiles(args)
                    if run.team and (run.agent is None or len(run.team) > 1):
                        run.agent = run.delegated = run.team[0]
                        goal = ((args.get("tasks") or [args])[0]).get("goal")
                        run.emit({"type": "delegation.start", "agent": run.agent, "also": run.team[1:], "goal": str(goal or "")[:300]})
                await self._poll_child(run, since)
                await asyncio.sleep(0.8)
        except asyncio.CancelledError:
            pass
        except Exception:
            pass  # the trace is a nicety: never break the run over it

    async def _finish_delegation(self, run: Run, call_id: str, ev: dict) -> None:
        """delegate_task returned: last look at the child, then one delegation.complete."""
        try:
            args, result = await self._parent_call(run, call_id)
            run.team = run.team or _profiles(args)
            await self._poll_child(run, 0)
            if run.agent is None and run.team:
                run.agent = run.delegated = run.team[0]
                if run.agent:
                    run.emit({"type": "delegation.start", "agent": run.agent, "goal": ""})
            results = (result or {}).get("results") or []
            run.summaries += [str(r.get("summary") or "") for r in results]
            steps = 0
            for child in run.children:
                meta = await self._json("GET", f"/api/sessions/{child}")
                steps += int((meta.get("session") or meta).get("tool_call_count") or 0)
            ok = all(r.get("status") in (None, "completed") for r in results) and not ev.get("error")
            dur = max((float(r.get("duration_seconds") or 0) for r in results), default=0) or float(ev.get("duration") or 0)
            for step_id in run.child_steps.values():
                run.emit({"type": "tool.completed", "stepId": step_id, "status": "done", "durationMs": 0})
            run.child_steps = {}
            if run.agent:
                run.emit({"type": "delegation.complete", "agent": run.agent, "also": run.team[1:], "steps": steps,
                          "durationMs": int(dur * 1000), "ok": ok})
                run.agent = None
        except Exception:
            pass

    def _translate(self, run: Run, ev: dict) -> None:
        name = ev.get("event") or ev.get("type") or ""
        if name == "tool.started":
            tool, preview = ev.get("tool") or "tool", str(ev.get("preview") or "")
            agent = "argus"
            if tool == "delegate_task":
                run.agent = _profile_from(preview) if re.search(r"profile", preview) else None
            step_id = uuid.uuid4().hex[:10]
            run.open_steps[str(ev.get("tool_call_id") or tool)] = step_id
            run.emit({"type": "tool.started", "step": {"id": step_id, "agent": agent, "tool": tool,
                                                         "preview": preview[:200], "status": "running"}})
            if tool == "delegate_task" and run.agent:
                run.delegated = run.agent
                run.emit({"type": "delegation.start", "agent": run.agent, "goal": preview[:300]})
        elif name in ("tool.completed", "tool.failed"):
            key = str(ev.get("tool_call_id") or ev.get("tool") or "tool")
            step_id = run.open_steps.pop(key, None)
            if step_id:
                err = bool(ev.get("error")) or name == "tool.failed" or str(ev.get("preview", "")).startswith("BLOCKED")
                run.emit({"type": "tool.completed", "stepId": step_id, "status": "error" if err else "done",
                          "durationMs": int(float(ev.get("duration") or 0) * 1000)})
        elif name == "subagent.start":
            agent = _profile_from(json.dumps(ev)) or run.agent
            if agent and agent != run.delegated and agent not in run.team:
                run.agent = run.delegated = agent
                run.emit({"type": "delegation.start", "agent": agent, "goal": str(ev.get("goal") or ev.get("preview") or "")[:300]})
        elif name == "subagent.complete":
            agent = run.agent or _profile_from(json.dumps(ev)) or "files"
            status = str(ev.get("status") or "")
            steps = ev.get("tool_calls") or ev.get("api_calls") or ev.get("iterations") or 0
            dur = ev.get("duration") or ev.get("duration_seconds") or (time.time() - run.started_at)
            run.emit({"type": "delegation.complete", "agent": agent, "steps": int(steps) if str(steps).isdigit() else 0,
                      "durationMs": int(float(dur) * 1000), "ok": status in ("", "completed", "success", "done")})
            run.agent = None
        elif name == "approval.request":
            shape = _approval_shape(ev, run.agent or "argus")
            run.approvals[shape["id"]] = ev
            run.emit({"type": "approval.request", "approval": shape})
        elif name == "message.delta":
            delta = ev.get("delta") or ev.get("text") or ""
            if delta:
                run.emit({"type": "message.delta", "text": delta})
        elif name == "run.completed":
            output = ev.get("output")
            if output is None:  # some versions only put it in the status
                asyncio.create_task(self._finish_from_status(run))
                run.done = True
                return
            self._complete(run, output)
        elif name in ("run.failed", "run.cancelled", "run.interrupted"):
            msg = ev.get("error") or {"run.cancelled": "Stopped.", "run.interrupted": "Hermes restarted during this run."}.get(name, "The run failed.")
            run.emit({"type": "run.failed", "error": str(msg)})
            run.done = True

    def latest_run(self, chat_id: str) -> Optional[dict]:
        """The chat's newest run with everything that happened in it so far. A page that was
        reloaded uses it to rebuild the trace and approval cards, then follows from there."""
        run = next((r for r in reversed(list(self.runs.values())) if r.chat_id == chat_id), None)
        if run is None:
            return None
        return {"runId": run.run_id, "text": run.text, "done": run.done, "events": list(run.events),
                "startedAt": datetime.fromtimestamp(run.started_at).isoformat(timespec="seconds")}

    async def stop(self, run_id: str) -> None:
        """Ask Hermes to interrupt the run. It answers with run.cancelled on the event stream."""
        run = self.runs.get(run_id)
        if run is None:
            raise HermesError("unknown run (the server may have restarted)", 404)
        if not run.done:
            await self._json("POST", f"/v1/runs/{run_id}/stop", json={})

    async def events(self, run_id: str, after: int = 0) -> AsyncIterator[dict]:
        """Replay what happened so far (from event number `after`), then follow live. Ends with the run."""
        run = self.runs.get(run_id)
        if run is None:
            yield {"type": "run.failed", "error": "unknown run (the server may have restarted)"}
            return
        sent = max(0, after)
        while True:
            while sent < len(run.events):
                yield run.events[sent]
                sent += 1
            if run.done and sent >= len(run.events):
                return
            run.changed.clear()
            try:
                await asyncio.wait_for(run.changed.wait(), timeout=15)
            except asyncio.TimeoutError:
                continue

    async def respond(self, run_id: str, approval_id: str, choice: str) -> None:
        run = self.runs.get(run_id)
        if run is None or approval_id not in run.approvals:
            raise HermesError("that approval is no longer waiting", 409)
        status = await self._json("GET", f"/v1/runs/{run_id}")
        controls = status.get("pending_controls") or []
        if isinstance(controls, dict):
            controls = list(controls.values())
        ev = run.approvals[approval_id]
        control = next((c for c in controls if str(c.get("prompt_id") or c.get("request_id")) == approval_id), None)
        # Hermes may list it under another id. Only the newest request can be that one: an older
        # card (timed out by now) must never answer the request that came after it.
        if control is None and len(controls) == 1 and approval_id == list(run.approvals)[-1]:
            control = controls[0]
        body: dict[str, Any] = {"choice": "once" if choice == "approved" else "deny"}
        if control:
            body["request_id"] = control.get("prompt_id") or control.get("request_id")
            if control.get("execution_generation") is not None:
                body["execution_generation"] = control["execution_generation"]
        elif ev.get("request_id") or ev.get("prompt_id"):
            body["request_id"] = ev.get("request_id") or ev.get("prompt_id")
            if ev.get("execution_generation") is not None:
                body["execution_generation"] = ev["execution_generation"]
        await self._json("POST", f"/v1/runs/{run_id}/approval", json=body)
        del run.approvals[approval_id]
        run.emit({"type": "approval.resolved", "approvalId": approval_id, "choice": choice})
