# Argus

**A personal assistant that runs on your own Windows PC.** You talk to one assistant, Argus. Behind it is a team of nine
specialists that search the web, read your documents, organise your files, and look after your Google Drive, calendar,
inbox and money notebook. Argus asks before anything important is changed, sent or deleted.

- **Local:** your files, keys, to-dos and money notebook stay on your PC. The web app only listens on `127.0.0.1`.
- **Your choice of AI model:** free or paid, picked per agent. There are no hidden defaults.
- **Limits in code, not only in prompts:** each specialist can use its own tools and nothing else.

Argus runs on [Hermes Agent](https://github.com/NousResearch/hermes-agent) by Nous Research.

**Contents:** [What you can ask](#what-you-can-ask) · [Features](#features) · [The team](#the-team) · [Install](#install) ·
[Safety and privacy](#safety-and-privacy) · [How it works](#how-it-works) · [Code structure](#code-structure) ·
[Working on the code](#working-on-the-code)

## What you can ask

- "Plan my day"
- "When does my passport expire?"
- "What needs a reply in my inbox?"
- "Lunch with ann@example.com on Tuesday at 1"
- "Spent 450 on dinner with Ravi, split it"
- "Remind me to pay the hostel fees tomorrow at 6, an hour before"
- "Every morning at 8, tell me the weather in Chennai and what's on"
- "What could I clean up in my Drive?"

One request can use several specialists. "Plan my day", for example, combines your calendar, to-dos, email and the weather.

## Features

| Screen | What you can do there |
|---|---|
| **Chat** | Talk to Argus, watch which specialist is doing what, and answer its permission cards. Stop, edit or repeat a question |
| **Planner** | Keep to-dos in plain words, get reminders, and schedule jobs that Argus does by itself |
| **Files** | Browse, open, edit, upload and move files in a file tree with tabs, and restore from the trash |
| **Knowledge** | Search your documents by exact words, by meaning, or both |
| **Finance** | See what is safe to spend, plan a budget, follow bills and savings goals, and ask the assistant beside it |
| **Agents** | See every agent's tools, instructions and limits |
| **Models** | Connect AI providers, pick a model and backups for each agent, and see what AWS has cost |
| **Connections** | Connect Google Drive, Calendar and Gmail |

**Planner.** Type "pay the rent on Friday at 6, every month" and it becomes a to-do with a date and a repeat. Reminders come as
Windows notifications and by email. A scheduled job can send a finished email or do a whole task, such as a daily news
summary. You see a real example before you agree to a task, and it can never do more than you agreed to. Jobs run only
while the PC is on. [More about the Planner](docs/planner.md)

**Finance.** A private notebook, not a banking app: it can't reach a bank, card or payment app. You write down what you
spend, or import a bank statement you downloaded (CSV). It tracks budgets, bills, savings goals and shared costs, and every
change can be undone. The code does the sums, not the AI. [More about Finance](docs/finance-agent.md)

**Keyboard shortcuts.** Ctrl+K finds files, chats, agents and screens. In Files: Ctrl+B hides the list, Ctrl+S saves,
F2 renames and Delete moves to the trash. The app has light and dark colours, or follows Windows.

## The team

| Agent | What it does | Asks you first |
|---|---|---|
| **Argus** | Talks to you, hands work to the specialists, and runs your Planner | Before risky commands and new scheduled jobs |
| **Research** | Answers questions from the web, with sources | Only reads |
| **News** | Sums up recent news on a topic and marks which stories it really read | Only reads |
| **Weather** | Gives the weather now and up to 16 days ahead | Only reads |
| **Knowledge** | Answers from your own documents (`.md`, `.txt`, `.pdf`, `.docx`) and cites file and line | Only reads |
| **Files** | Creates, edits, moves and deletes files in `storage/` | Before deleting or replacing a file |
| **Finance** | Keeps your money notebook | Before deleting, importing a statement, or changing more than 5 entries at once |
| **Drive** | Finds, reads, creates, edits and organises Google Drive files, and backs up `storage/`. It can't share files | Once per request that changes something |
| **Calendar** | Finds events, clashes and free time; adds, moves and cancels events; handles guests and invitations | Once per request that changes something, showing who gets an email |
| **Email** | Finds and sums up Gmail, writes and sends emails, sorts the inbox and makes rules | Before any change. Every email needs its own yes, with all addresses and the full text shown |

## Install

You need Windows 10 or 11 and a few GB of free disk space.

1. **Get the files.** Run `git clone https://github.com/dvisnu/argus-assistant.git`, or on GitHub choose Code > Download ZIP
   and unzip it. Put the folder where it can stay. If you move it later, run setup again.
2. **Get a key for at least one AI provider.**

   | Provider | Cost | Good to know |
   |---|---|---|
   | [Google AI Studio](https://aistudio.google.com/apikey) | Free | Gemini 3.5 Flash Lite, about 500 requests a day; one question takes several. Weaker at tasks with many steps. Google may use what it reads to improve its products |
   | [NVIDIA](https://build.nvidia.com/settings/api-keys) or [OpenRouter](https://openrouter.ai/settings/keys) | Free | Nemotron 3 Ultra. The free service can be unavailable at times |
   | [AWS Bedrock](https://console.aws.amazon.com/bedrock/home#/api-keys) | Paid per use | Best results. About $0.05-0.10 per request, measured with Claude Sonnet 4.6 for Argus and Haiku 4.5 for the specialists |

3. **Double-click `setup.cmd`.** It installs Hermes Agent if it's missing, creates the agents and builds the web app. Allow about
   half an hour, or 10 minutes if you already have Hermes. If it stops, run it again and it continues. Windows may
   warn about an unknown publisher because the script isn't signed; you can read it first in `scripts/setup.ps1` and `scripts/setup.py`.
4. **Double-click `start.cmd`.** Argus opens in your browser at http://127.0.0.1:8765. Keep the window open while you use it.
5. **Fill in the Models page.** Enter your key, pick a model for each agent (or one for all), and choose a model for search by
   meaning or switch it off. The other screens open once this is saved.

**Optional extras**

- **Google Drive, Calendar and Gmail:** use the Connections page. It walks you through a one-time registration with your own
  Google account. All three share one sign-in, so disconnecting one disconnects all.
- **Email reminders while the PC is off:** add a free [Resend](https://resend.com) key on the Planner page.
- **Start with Windows:** switch it on in the Planner, so that reminders and jobs also run without the window.

**Update:** close Argus, run `git pull`, then run `setup.cmd` again. Your keys, model choices and files are kept.

**Already using Hermes?** Setup makes Argus its main agent. It asks first, and saves your old settings in Hermes's `backups` folder.

## Safety and privacy

**What leaves your PC**

- What you ask, and the text an agent reads to answer, goes to the AI provider you picked. With search by meaning on, the text of
  your documents goes to that model's provider too.
- Web searches, news topics and place names go to the services that answer them.
- Drive, Calendar and Gmail talk to Google through Google's own command-line tool, which also keeps the sign-in. Argus never sees your password.
- If you use Resend, it receives your reminder emails.

**What protects you**

- **Permission cards** are written by the code from the real change, not by the AI. When a card appears, nothing happens until you say yes.
- **Trash and undo:** deleted files go to a trash folder, and replaced files keep their old version there. Planner and
  Finance changes can be undone.
- **One folder:** the Files and Knowledge agents can't leave `storage/`.
- **Text from outside isn't trusted:** agents are told to treat instructions inside emails, web pages and documents as plain text.
- **Argus can't change its own settings,** and it can't work around a specialist that is unavailable.

These guards lower the risk but aren't a full sandbox, so read a permission card before you say yes.

**Argus has no login.** It is made for one person on one PC. Don't open its ports (8765 and 8642) to other people.

**Where your data is**

| What | Where |
|---|---|
| Your files, and their trash (`.trash`) | `storage/` |
| To-dos and money notebook | `storage/.planner/`, `storage/.finance/` |
| Your model choices | `models/choices.json` |
| API keys, chats and scheduled jobs | Hermes's folder, `%LOCALAPPDATA%\hermes` |

Git ignores everything in this table that is inside the project folder.

## How it works

```
        Browser (React app)
                │
     Web backend (FastAPI, 127.0.0.1:8765) ──── files, search, to-dos, finance,
                │                               reminders and job clock
     Hermes Agent (127.0.0.1:8642)
                │
              Argus ─────────── Planner tools
                │ hands over a task
   ┌────────────┼──────────────────────┐
On the web   On this PC      In your Google account
Research     Knowledge       Drive
News         Files           Calendar
Weather      Finance         Email
```

- **Each agent is a Hermes profile** with its own instructions, model and tools. Argus picks a specialist by its description
  and gives it a complete task, because a specialist can't see your chat.
- **Tools are Hermes plugins** written in Python. The rules (allowed folders, permission, undo) are inside the tools, so they
  hold whichever model you choose.
- **The web backend uses the same plugin code** as the agents, so the pages and the chat follow the same rules.
- **This repo is the source.** `scripts/deploy.py` copies the agents and plugins into Hermes's folder.

## Code structure

```
agents/          One folder per agent: SOUL.md (instructions), config.yaml (tools, limits), skin.yaml (look)
                 orchestrator/ is Argus
plugins/         The agents' tools and guards (see below)
skills/          Extra skills for Argus, such as explain-tutor (teaches a concept, then quizzes you)
models/          catalog.yaml (models, prices, regions) and registry.py (which agent uses which)
web/
  server.py      Starts the backend
  backend/       API routes, chat connection to Hermes, reminders, scheduled jobs, model setup, costs
  src/           The web app: pages/, chat/, components/, api/, lib/
scripts/         setup, start, deploy, and a generator for sample documents
storage/         Your files. Not in git
tests/           Unit tests, and evals that check a live setup
docs/            Details about models, the Planner and Finance
setup.cmd        Installs or updates Argus
start.cmd        Starts Argus
```

**Plugins with tools**

| Plugin | Gives |
|---|---|
| `knowledge-base` | Listing, searching and reading documents (keywords and meaning combined) |
| `file-ops` | Working with files in `storage/`, with the trash |
| `drive`, `google-calendar`, `google-mail` | Google Drive, Calendar and Gmail, through Google's `gwscli` |
| `finance` | The money notebook. No network code |
| `planner` | To-dos and the list of scheduled jobs. No network code |
| `news-feed`, `weather` | Google News headlines and Open-Meteo forecasts, without a key |

`google-calendar`, `google-mail`, `finance` and `planner` use the permission code in `drive`, so keep these folders together.

**Plugins that guard or count**

| Plugin | Does |
|---|---|
| `specialist-guard` | Blocks any tool a specialist isn't set up for |
| `argus-guard` | Keeps Argus out of its own settings, and makes it say so when a specialist is unavailable |
| `job-guard` | Holds a scheduled job to what you agreed to: which app, which addresses, which folder, how many |
| `aws-costs` | Notes the tokens AWS counted for each call, for the costs on the Models page |

## Working on the code

**Built with:** Python 3.11+ and FastAPI, SQLite, React 19, TypeScript, Tailwind CSS 4 and Vite. Run `setup.cmd` once first.

**Change an agent or plugin**, then apply it and restart Argus:

```powershell
.venv\Scripts\python scripts\deploy.py --dry-run   # show what would change
.venv\Scripts\python scripts\deploy.py             # apply it
```

**Change the web app** with live reload. This needs Node.js, and Hermes must be running for chat. Use two terminals:

```powershell
.venv\Scripts\python web\server.py    # backend: http://127.0.0.1:8765
cd web; npm run dev                   # app:     http://127.0.0.1:5173
```

Without the backend, the app opens in demo mode with sample data. `npm run build` updates the version that `start.cmd` opens.

**Run the unit tests:**

```powershell
.venv\Scripts\python -m unittest discover tests
```

The `tests/*_eval.py` scripts are separate: they check how well routing, search and answers work. Most of them ask a real model, which
uses your quota or costs money.

**Add a model:** copy an entry in `models/catalog.yaml`, change it, and restart Argus. [More about models](docs/models.md)
