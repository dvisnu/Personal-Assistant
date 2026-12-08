# Learning notes

Notes from each step of building the assistant. Read top to bottom.

---

## Lesson 0: What an agent is

- An **LLM** on its own only turns text in into text out.
- An **agent** = LLM + **tools** + a **loop**:
  1. The model gets a goal and a list of tools (each has a name, description and parameter schema).
  2. It answers either with text (done) or a **tool call** (`web_search(query="...")`).
  3. The runtime runs the tool and feeds the result back.
  4. Repeat until the model answers with text.
- **Hermes Agent** is a ready-made runtime: it provides the loop, built-in tools, memory,
  skills, a scheduler and chat-app gateways. We configure and extend it rather than writing the loop.

## Lesson 0.1: The orchestrator pattern

One main agent talks to the user and **delegates** to specialists. Benefits:
- **Focus:** each specialist has its own instructions (`SOUL.md`) and skills.
- **Context isolation:** a specialist reads 50 pages and returns a 1-page summary;
  the orchestrator's context window stays clean.
- **Least privilege:** e.g. the File agent can only touch `storage/`.
- **Cost:** cheap models for simple specialists, a strong model for the orchestrator.

In Hermes: each specialist is a **profile** (an independent agent with its own home
folder); the orchestrator uses the `delegate_task` tool, routed to profiles by name + description.

## Lesson 1: Rate limits and why agents burn through them

- RPM / TPM / RPD = requests per minute / tokens per minute / requests per day.
- Every loop step is a request, so one task costs about 10–20 requests.
- That's why model choice depends on the **role**, not just on how smart the model is:
  see `models.md`.
- TPM also limits **request size**: Hermes sends its system prompt + every tool definition
  on every request, so a model with a tiny TPM can't even accept one request.

## Lesson 1.1: Config as code

Hermes stores its settings in its home folder (`%LOCALAPPDATA%\hermes`). We keep the
source of truth in this git repo and deploy it there, so we get history, undo, and
a reproducible setup.
