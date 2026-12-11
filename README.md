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
| `plugins/specialist-guard/` | Blocks any tool a delegated specialist isn't configured for |
| `plugins/knowledge-base/` | `kb_list` / `kb_search` / `kb_read`: read-only, confined to `storage/` |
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
