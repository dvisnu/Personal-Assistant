# Model allocation

**You pick every model on the web UI's Models page. There are no defaults.** Until each agent has a model with a key, and search by
meaning has one or is off, the rest of Argus stays closed (`ready()` in `web/backend/models.py`). Keys for NVIDIA, OpenRouter, Google and
AWS go in on the same page. The list of models is `models/catalog.yaml`; your choices are saved in `models/choices.json` (only on your
PC, not in git), and `scripts/deploy.py` respects them.

## AWS Bedrock (added 2026-12-24, paid)

One Bedrock API key, entered on the Models page. USD per 1M tokens in `us-west-2`, from AWS's price list:

| Model | Bedrock ID | Reads | Writes |
|---|---|---|---|
| gpt-oss-120b | `openai.gpt-oss-120b-1:0` | 0.15 | 0.60 |
| Qwen3 235B A22B 2507 | `qwen.qwen3-235b-a22b-2507-v1:0` | 0.22 | 0.88 |
| MiniMax M2.5 | `minimax.minimax-m2.5` | 0.30 | 1.20 |
| Mistral Large 3 | `mistral.mistral-large-3-675b-instruct` | 0.50 | 1.50 |
| DeepSeek V3.2 | `deepseek.v3.2` | 0.62 | 1.85 |
| Claude Haiku 4.5 | `global.anthropic.claude-haiku-4-5-20251001-v1:0` | 1 | 5 |
| Claude Sonnet 4.6 | `global.anthropic.claude-sonnet-4-6` | 3 | 15 |
| Claude Opus 4.6 | `global.anthropic.claude-opus-4-6-v1` | 5 | 25 |
| Cohere Embed v4 (embeddings) | `global.cohere.embed-v4:0` | 0.12 | - |

- Other regions differ: Mumbai costs about 20% more for the five non-Claude chat models, Claude and Cohere cost the same
  everywhere. `models/catalog.yaml` has every region, and the page shows yours.
- `global.` = AWS may answer from any of its regions. The other models run only in the region you pick.
- Regions with every model: Oregon, Ohio, Mumbai, Sydney, Tokyo. N. Virginia lacks Qwen3 235B.
- Checked live 2026-12-24: Argus on Opus 4.6 with weather, knowledge and drive on Haiku 4.5 (read-only questions).
  Not checked: tool use on the other five models, and changing files or Drive on any AWS model.
- Cost seen there: about $0.12 per question in a new chat, almost all of it Argus on Opus (Hermes's estimate).
- **What it really cost** is at the bottom of the Models page, all time, per model and in total (`plugins/aws-costs/`,
  `web/backend/costs.py`): the tokens AWS counted for each call x AWS's list price for your region. Hermes's own number is
  too low for Haiku 4.5 (it uses $0.80 / $4). Not in it: tax, credits, answers cut off before AWS sent the count (Stop),
  and a few test requests plus the first Cohere indexing from before the list existed. The AWS bill has the last word.
- Cohere's similarity floor is 0.27, measured on 13 sample questions + 5 the notes can't answer (Gemini's: 0.66).

## Which model fits which agent (free tiers)

These were the defaults until 2026-12-24. Now they're only advice, with what we learned from testing.

Limits: RPM = requests/minute, TPM = tokens/minute, RPD = requests/day.

**Rule of thumb:** one agent task costs about 10–20 requests (each think → tool → read
step is one request). A model's RPD divided by ~15 is roughly how many tasks per day it can handle.

| Role | Provider | Model | Limits | Notes |
|---|---|---|---|---|
| Orchestrator | NVIDIA (`provider: nvidia`, first-class in Hermes) | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM | MoE: 550B total / 55B active. Verified in Hermes catalog: tool calling ✓, 1M context |
| Orchestrator fallback | OpenRouter | nvidia/nemotron-3-ultra-550b-a55b:free | free-tier limits | Same model, different provider: the fallback has the same "brain" |
| Research agent | NVIDIA | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM (shared with Argus) | Must actually use tools; Gemini skipped page reads and faked "(read)" labels (Lesson 5.1) |
| Knowledge agent | NVIDIA → OpenRouter (same model) | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM (shared) | Must retry searches with other words. Reads private documents: **no Gemini fallback** |
| News agent | NVIDIA → OpenRouter (same model) | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM (shared) | Must read pages before writing (same reason as research), so no Lite fallback |
| Drive agent | NVIDIA → OpenRouter (same model) | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM (shared) | Must search again and read before answering. Reads private files: **no Gemini fallback** |
| Calendar agent | NVIDIA → OpenRouter (same model); picked on the Models page: Claude Haiku 4.5, backup MiniMax M2.5 | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM (shared) | Must get dates right and use several tools. Reads private events: **no Gemini fallback** |
| Email agent | NVIDIA → OpenRouter (same model); picked on the Models page: Claude Haiku 4.5, backup MiniMax M2.5 | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM (shared) | Must follow instructions strictly: it reads text written by strangers. Private emails: no Gemini fallback |
| Finance agent | Pick one on the Models page, like for Email and Calendar | | | Must copy amounts exactly and call tools instead of doing sums. Sees your spending: no free model that learns from what you send. Tried with Claude Haiku 4.5 (16 real conversations) |
| Weather agent | Google AI Studio → NVIDIA | Gemini 3.5 Flash Lite | 15 RPM, 500 RPD | One tool call + fixed format; own quota, so it spares the shared NVIDIA limit |
| Format-only specialists | Google AI Studio | Gemini 3.5 Flash Lite | 15 RPM, 250K TPM, 500 RPD | Good at following output formats/style; weak at following tool procedures |
| Format-only specialists | Google AI Studio | Gemini 3.1 Flash Lite | 15 RPM, 250K TPM, 500 RPD | Second, separate daily budget |
| Fallback | OpenRouter | free models (`:free`) | check dashboard | Used when the others are rate-limited |
| Embeddings | Google AI Studio | Gemini Embedding 2 (`gemini-embedding-2`) | 100 RPM, 30K TPM, 1K RPD | Knowledge agent hybrid search. 768 dims; no `task_type`: task goes in the text (`task: search result \| query: …` / `title: … \| text: …`). Vectors cached on disk: each passage embedded once, then 1 request per search |

## Avoid in agent loops

- Gemini 3.8 / 3.6 / 3 Flash, Robotics ER: only **20 RPD**, used up by about one task.
- Gemma 4 26B/31B: generous RPD, but **16K TPM** is smaller than one Hermes request
  (system prompt + tool definitions), so requests will likely be rejected.

## Privacy

Google AI Studio's free tier may use prompts to improve Google products. Sensitive
personal data (private files, finances) should go through a model with better data terms.

Privacy is **system-wide**, not per agent: the knowledge agent's answer (quoting your
documents) goes back to Argus, so it passes through Argus's providers too, fallbacks included.

The Models page shows a warning next to a Google model on an agent that reads your files. The choice is yours.

History:
- Phase 4.3: knowledge agent on NVIDIA, then OpenRouter, same model. Gemini fallback deliberately removed.
- **Decided 2026-12-11 (user):** Argus keeps its Gemini last-resort fallback, and Phase 4.4
  embeddings use Gemini Embedding 2 (Google AI Studio free tier). Accepted trade-off:
  document text may reach Google's free tier. Free-tier terms of NVIDIA's API and
  OpenRouter's free providers are still unverified.
