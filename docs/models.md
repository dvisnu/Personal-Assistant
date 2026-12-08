# Model allocation

All free tiers. Limits: RPM = requests/minute, TPM = tokens/minute, RPD = requests/day.

**Rule of thumb:** one agent task costs about 10–20 requests (each think → tool → read
step is one request). A model's RPD divided by ~15 is roughly how many tasks per day it can handle.

| Role | Provider | Model | Limits | Notes |
|---|---|---|---|---|
| Orchestrator | NVIDIA (`provider: nvidia`, first-class in Hermes) | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM | MoE: 550B total / 55B active. Verified in Hermes catalog: tool calling ✓, 1M context |
| Orchestrator fallback | OpenRouter | nvidia/nemotron-3-ultra-550b-a55b:free | free-tier limits | Same model, different provider: the fallback has the same "brain" |
| Research agent | NVIDIA | nvidia/nemotron-3-ultra-550b-a55b | 40 RPM (shared with Argus) | Must actually use tools; Gemini skipped page reads and faked "(read)" labels (Lesson 5.1) |
| Format-only specialists | Google AI Studio | Gemini 3.5 Flash Lite | 15 RPM, 250K TPM, 500 RPD | Good at following output formats/style; weak at following tool procedures |
| Format-only specialists | Google AI Studio | Gemini 3.1 Flash Lite | 15 RPM, 250K TPM, 500 RPD | Second, separate daily budget |
| Fallback | OpenRouter | free models (`:free`) | check dashboard | Used when the others are rate-limited |
| Embeddings | Google AI Studio | Gemini Embedding 2 | 100 RPM, 30K TPM, 1K RPD | Phase 4 semantic search |

## Avoid in agent loops

- Gemini 3.8 / 3.6 / 3 Flash, Robotics ER: only **20 RPD**, used up by about one task.
- Gemma 4 26B/31B: generous RPD, but **16K TPM** is smaller than one Hermes request
  (system prompt + tool definitions), so requests will likely be rejected.

## Privacy

Google AI Studio's free tier may use prompts to improve Google products. Sensitive
personal data (private files, finances) should go through a model with better data terms.
We'll enforce this with routing rules in Phase 3/5.
