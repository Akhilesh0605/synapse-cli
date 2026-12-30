# Phase 3 Audit — Prompt & Token Architecture

**Date:** 2026-10-30
**Branch/HEAD:** `main` / `9fd81c1` (working tree intentionally dirty; `src/synapsecli/` untracked/ignored)
**Scope:** audit only — no behaviour changes described here.

## 1. Repository state

- `git status`: 19 untracked, 56 deleted (`app/` legacy tree), 12 modified. No reset/clean/stash/stage/commit performed.
- Prior artifacts preserved: `benchmark_report.json`, `live_report.json`, `live_commands.csv`, `phase1_*`, `phase2_*`.
- Phase 2 baseline: **325 tests passing**, offline **519/519**.

## 2. Call architecture

| Stage | Symbol | Provider call |
|---|---|---|
| Intent | `llm/client.py::generate_command` | `complete_with_usage(..., stage="intent")` |
| AI answer | `llm/client.py::generate_ai_response` | `complete_with_usage(..., stage="ai")` |
| Shell | `llm/shell_generator.py::generate_shell_command` | `complete_with_usage(..., stage="shell")` |

`complete_with_usage()` lives in `llm/usage.py` and falls back to
`provider.complete()` for duck-typed providers. `OpenAICompatibleProvider.complete()`
delegates to `complete_with_usage().text`, so there is a single request path.

Provider resolution: `provider_factory.get_default_provider()` (Phase 2,
config-fingerprinted cache). The live harness injects a provider directly, so it
does **not** exercise the factory cache.

## 3. Token measurement methodology

- Source of truth: provider-reported `response.usage` (`prompt_tokens`,
  `completion_tokens`, `total_tokens`).
- Missing usage → `None`. Never estimated from characters.
- Controlled measurement: one real Groq call per prompt with
  `model=openai/gpt-oss-120b`, `temperature=0`, `max_tokens=48`, representative
  user messages (`[OS: …]` + a short request for intent; `[OS]/[INTENT]` for shell).
- Per-request live measurement: `RecordingProvider` records one usage record per
  provider call with stage, model, tokens, and latency.

## 4. Baseline prompt footprint (measured, Phase 1)

| Prompt | chars | prompt tokens |
|---|---|---|
| `INTENT_SYSTEM_PROMPT` | 16,175 | **3,489** |
| `SHELL_SYSTEM_PROMPT` | 12,242 | **2,482** |
| Combined system prompts | — | **5,971** |

## 5. Identified inefficiencies

1. **Decorative separators** — ~40 lines of 50 dashes in each prompt.
2. **Pretty-printed JSON examples** — 17+ intent examples and 4 shell examples,
   each expanded over 12–15 lines with indentation.
3. **Blank-line runs** between every section.
4. **Duplicated rules** (e.g. "requires_shell must be true" stated twice; JSON-only
   rules restated in several places).
5. **No usage observability** — `complete()` discarded `response.usage`, so token
   cost could not be tracked per stage.
6. **No output-length limits** — no `max_tokens` is set for either stage.
7. **Dynamic prompt growth** — `[MEMORY: …]` is prepended to the intent user
   message; size is unbounded by construction (bounded in practice to top-5 rows).

## 6. Constraints recorded before editing

- Offline evaluation stubs both LLMs, so it **cannot** detect prompt regressions.
  Only live evaluation can, and it is non-deterministic.
- Policy/validators/executor/confirmation/retry must not change.
- One-call architecture is research-only; no production routing.
