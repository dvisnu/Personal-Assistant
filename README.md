# Argus, a personal assistant (built on Hermes Agent)

A multi-agent personal assistant. One **orchestrator** talks to the user and
delegates work to **specialist agents** (research, knowledge, files, ...).

Runtime: [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research,
installed natively on Windows. This repo holds our configuration **as code**:
agent definitions, skills and MCP configs live here, under git, and a deploy
script copies them into the Hermes home folder (`%LOCALAPPDATA%\hermes`).

## Install it on your PC

You need Windows 10 or 11 and a few GB of free disk space. Everything runs on your own PC; your files, keys and Google
sign-in stay there. What you ask, and the text an agent reads to answer, goes to the AI model you choose.

1. **Get the files.** `git clone https://github.com/dvisnu/Personal-Assistant.git`, or on GitHub: Code > Download ZIP,
   then unzip it. Put the folder where it can stay: Argus stops working if you move it (run setup again if you do).
2. **Get a key for an AI model.** At least one of these:

   | Key | Cost | Good to know |
   |---|---|---|
   | [Google AI Studio](https://aistudio.google.com/apikey) | free | 15 requests a minute and about 500 a day; one question takes 4 to 10, so ask one thing at a time. Weaker at tasks with many steps. Google may use what it reads to improve its products |
   | [NVIDIA](https://build.nvidia.com) and [OpenRouter](https://openrouter.ai/keys) | free | Nemotron 3 Ultra. It has been down on both since 2026-12-24 |
   | [AWS Bedrock](https://console.aws.amazon.com/bedrock/home#/api-keys) | paid, per use | Best results. Measured: about $0.05-0.10 per request with Claude Sonnet 4.6 for Argus and Haiku 4.5 for the agents |

3. **Double-click `setup.cmd`.** It installs Hermes Agent if you don't have it, and sets up all the agents. It asks for no keys.
   Without Hermes, allow about half an hour; with it, about 10 minutes. If it stops, run it again: it goes on where it left off. If
   Windows warns about an unknown publisher, that's because the script isn't signed; you can read it first (`scripts/setup.ps1`, `scripts/setup.py`).
4. **Double-click `start.cmd`.** Argus opens in your browser. Keep the window open while you use it.
5. **Set up the Models page.** Argus opens there, and the other screens stay closed until it's done: connect a company with your key,
   pick a model for each agent (or one for all), and pick a model for search by meaning or turn it off. Then press Save.

**Optional:** Google Drive, Calendar and Gmail, on the Connections page. The page walks you through a one-time registration with
your own Google account.

**Update:** close Argus, get the new files (`git pull`), and run `setup.cmd` again. Your keys, model choices and files are kept.

**Already using Hermes?** Setup makes Argus its main agent. It asks first, and saves your old settings in Hermes's `backups` folder.

**Only for you:** Argus has no login. Don't open its ports (8765, 8642) to other people.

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
| `agents/finance/` | **Finance agent**: your own money notebook. Writes down spending and income, makes budgets, keeps track of bills, savings goals and who owes whom, reads a bank statement you downloaded (CSV), and tells you what is safe to spend. It can't reach a bank, card or payment app. Asks before deleting or taking over a statement. Try it: `hermes -p finance chat`. Plan and rules: `docs/finance-agent.md` |
| `plugins/specialist-guard/` | Blocks any tool a delegated specialist isn't configured for |
| `plugins/knowledge-base/` | `kb_list` / `kb_search` / `kb_read`: read-only, confined to `storage/` |
| `plugins/news-feed/` | `news_headlines`: recent headlines from Google News RSS (no key; personal use) |
| `plugins/weather/` | `weather_forecast`: Open-Meteo forecast (no key) |
| `plugins/drive/` | `drive_search` / `drive_read` / `drive_report` / `drive_create` and tools to make folders, trash, restore, move, copy, edit and back up, through Google's `gwscli`, with one permission prompt per request that changes something; also the fixed `Argus/` folders and the guard that stops Argus's terminal from using Drive unasked |
| `plugins/google-calendar/` | `calendar_events` / `calendar_free` / `calendar_add` / `calendar_change` / `calendar_delete` / `calendar_reply`, through Google's `gwscli`. Uses the permission and safety code in `plugins/drive/`, so both folders are needed |
| `plugins/google-mail/` | `mail_search` / `mail_read` / `mail_waiting` / `mail_list` / `mail_send` / `mail_draft` / `mail_sort` / `mail_rule`, through Google's `gwscli`. Uses the permission and safety code in `plugins/drive/`, so both folders are needed |
| `plugins/finance/` | The 16 `money_*` tools over one notebook on this PC (`storage/.finance/`). No network code. Uses the permission code in `plugins/drive/`, so both folders are needed |
| `plugins/planner/` | The **Planner**: to-dos in plain words, repeats and undo, in one notebook on this PC (`storage/.planner/`), and the notebook of scheduled jobs (in Hermes's folder). No network code. The clocks are in `web/backend/reminders.py` and `web/backend/jobs.py`. Plan and rules: `docs/planner.md` |
| `plugins/job-guard/` | While a scheduled job runs, lets it do only what you said yes to: which app, which addresses, which folder, how many. In every profile |
| `web/` | **Web UI** (React + TypeScript + Tailwind): Chat, Planner, Files, Knowledge, Finance, Agents, Models, Connections. Without the backend it runs in demo mode on a copy of the sample files |
| `web/server.py`, `web/backend/` | **Web UI backend** (FastAPI, 127.0.0.1:8765): files + trash via `fs.py`, search via `kb.py`, chat via Hermes's API server (127.0.0.1:8642) |
| `setup.cmd`, `scripts/setup.ps1`, `scripts/setup.py` | One-time setup: Hermes, keys, models, profiles, web page. Safe to run again |
| `start.cmd`, `scripts/start.ps1`, `scripts/start.py` | Starts Hermes (if needed) and the web UI, and opens the browser |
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

`start.cmd` runs the built page. To work on the UI itself, run it live instead (two terminals; needs Node.js, and `npm install` in `web/`):

```powershell
.venv\Scripts\python web\server.py     # backend  -> http://127.0.0.1:8765
cd web; npm run dev                      # UI       -> http://127.0.0.1:5173
```

**Shortcuts:** Ctrl+K finds files, chats, agents and screens. In Files: Ctrl+B hides the list, Ctrl+S saves, F2 renames,
Delete moves to the trash (it asks first). Light, dark or "same as Windows" is at the bottom of the menu.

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
