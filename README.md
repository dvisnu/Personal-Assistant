# Personal Assistant (built on Hermes Agent)

A multi-agent personal assistant. One **orchestrator** talks to the user and
delegates work to **specialist agents** (research, knowledge, files, ...).

Runtime: [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research,
installed natively on Windows. This repo holds our configuration **as code**:
agent definitions, skills and MCP configs live here, under git, and a deploy
script copies them into the Hermes home folder (`%LOCALAPPDATA%\hermes`).

## Architecture

```
                 You (terminal → later Telegram/Discord)
                              │
                     ┌────────▼────────┐
                     │  ORCHESTRATOR   │
                     └────────┬────────┘
                    delegate_task (routed by agent name)
      ┌──────────────┬────────┴───────┬──────────────┐
 ┌────▼─────┐  ┌─────▼──────┐  ┌──────▼─────┐  ┌─────▼─────┐
 │ Research │  │ Knowledge  │  │   File     │  │  Drive /  │
 │  agent   │  │   agent    │  │   agent    │  │  more…    │
 └──────────┘  └────────────┘  └────────────┘  └───────────┘
```

## Layout

| Path | Purpose |
|---|---|
| `agents/orchestrator/` | **Argus**, the main agent (= Hermes's default profile): `SOUL.md` + `config.yaml` |
| `agents/<name>/` | One folder per specialist (= a Hermes profile of the same name) |
| `agents/research/` | **Research agent**: web-only tools, cited briefs. Try it: `hermes -p research chat` |
| `agents/knowledge/` | **Knowledge agent**: answers from your documents in `storage/` with `file:lines` citations, read-only. Try it: `hermes -p knowledge chat` |
| `agents/files/` | **File agent**: creates, edits, moves and deletes files in `storage/` (deletes go to the trash). Try it: `hermes -p files chat` |
| `agents/news/` | **News agent**: digest of recent news on a topic, each story marked (read) or (headline only). Try it: `hermes -p news chat` |
| `agents/weather/` | **Weather agent**: now and up to 16 days ahead for a named place. Try it: `hermes -p weather chat` |
| `agents/drive/` | **Drive agent**: finds and reads files in your Google Drive and reports what could be cleaned up (no prompt for reading); saves, edits, copies, moves, renames, trashes and restores files, makes folders, and backs up `storage/` (asks once per request). Try it: `hermes -p drive chat` |
| `agents/calendar/` | **Calendar agent**: what's on, clashes and free time from all your Google calendars (no prompt for reading); adds, moves and cancels events on your main one, with repeats, reminders and guests, and answers invitations (asks once per request, and names everyone Google will email). Try it: `hermes -p calendar chat` |
| `agents/email/` | **Email agent**: finds, reads and sums up Gmail, says what needs a reply and who hasn't answered (no prompt for reading); sends, replies, forwards and drafts, archives, labels, trashes and restores, makes rules (asks first; every email needs its own yes, with the full text and all addresses on the card). Can't open notes, files or Drive |
| `plugins/specialist-guard/` | Blocks any tool a delegated specialist isn't configured for |
| `plugins/knowledge-base/` | `kb_list` / `kb_search` / `kb_read`: read-only, confined to `storage/` |
| `plugins/news-feed/` | `news_headlines`: recent headlines from Google News RSS (no key; personal use) |
| `plugins/weather/` | `weather_forecast`: Open-Meteo forecast (no key) |
| `plugins/drive/` | `drive_search` / `drive_read` / `drive_report` / `drive_create` and tools to make folders, trash, restore, move, copy, edit and back up, through Google's `gwscli`, with one permission prompt per request that changes something; also the fixed `Argus/` folders and the guard that stops Argus's terminal from using Drive unasked |
| `plugins/google-calendar/` | `calendar_events` / `calendar_free` / `calendar_add` / `calendar_change` / `calendar_delete` / `calendar_reply`, through Google's `gwscli`. Uses the permission and safety code in `plugins/drive/`, so both folders are needed |
| `plugins/google-mail/` | `mail_search` / `mail_read` / `mail_waiting` / `mail_list` / `mail_send` / `mail_draft` / `mail_sort` / `mail_rule`, through Google's `gwscli`. Uses the permission and safety code in `plugins/drive/`, so both folders are needed |
| `web/` | **Web UI** (React + TypeScript + Tailwind): Chat, Files, Knowledge, Agents, Connections. Without the backend it runs in demo mode on a copy of the sample files |
| `web/server.py`, `web/backend/` | **Web UI backend** (FastAPI, 127.0.0.1:8765): files + trash via `fs.py`, search via `kb.py`, chat via Hermes's API server (127.0.0.1:8642) |
| `scripts/deploy.py` | Applies `agents/` and `plugins/` to Hermes. Run with `--dry-run` first |
| `scripts/make_sample_kb.py` | Writes made-up test documents into `storage/samples/` |
| `tests/` | Unit tests (`python -m unittest discover tests`), routing eval, retrieval eval |
| `skills/` | Our custom Hermes skills (`SKILL.md` files) |
| `.env.example` | Which API keys are needed (real values live only in Hermes's `.env`) |
| `storage/` | The File agent's sandbox: user files live here (not committed to git) |
| `docs/LEARNING.md` | Lesson notes, written as we build |
| `docs/models.md` | Which model each agent uses, and why |

## Deploying changes

```powershell
python scripts/deploy.py --dry-run   # preview
python scripts/deploy.py             # apply (old SOUL.md is backed up)
```

Then start a new Hermes session: SOUL and memory are loaded at session start.

## Web UI

One-time setup (needs `API_SERVER_ENABLED=true` and an `API_SERVER_KEY` in Hermes's `.env`):

```powershell
python -m venv .venv; .venv\Scripts\pip install -r web\requirements.txt
cd web; npm install
```

Run (two terminals):

```powershell
.venv\Scripts\python web\server.py     # backend  -> http://127.0.0.1:8765
cd web; npm run dev                      # UI       -> http://127.0.0.1:5173
```

**Google Drive:** open Connections and click Connect. The first time only, the page also walks you through
registering with Google (one click there, one downloaded file).

**Google Calendar and Gmail:** the Connect buttons below Drive. All share one Google sign-in, so disconnecting one
disconnects all of them.

Or `cd web; npm run build` once, then only the backend: it serves the built UI on http://127.0.0.1:8765.

## Roadmap

0. Setup: install Hermes, connect models
1. One agent done well: SOUL.md, memory, first skill
2. Research agent (profile)
3. Orchestrator + delegation
4. Knowledge agent (search → embeddings)
5. File agent (sandboxed to `storage/`)
6. Google Drive + other free integrations
7. Always-on: chat gateway + scheduled jobs; file-upload UI
8. Hardening: test suite, cost/rate limits, prompt-injection defences
