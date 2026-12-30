# Phase 3 Optimization Report — Prompt Efficiency & Token Observability

**Scope:** prompt compaction + provider usage capture. No changes to policy,
validators, executor, sandbox, confirmation, retry, datasets, or scoring.

## 1. Prompt changes (mechanical, content-preserving)

Both prompts were compacted with a mechanical transform:

1. Separator lines of 3+ dashes → `---` (structure retained, noise removed).
2. Runs of blank lines collapsed to one.
3. Trailing whitespace stripped.
4. Valid JSON example blocks collapsed to single-line JSON
   (`json.dumps(separators=(",", ":"))`). Invalid schema placeholders
   (`true | false`) were left untouched.

**No instruction, example, capability, parameter, risk, clarification, or
refusal rule was removed.** Verification compared every non-JSON instruction
line in the originals against the new prompts:

```
intent_prompt: instruction lines=264 missing_in_new=0
shell_prompt:  instruction lines=185 missing_in_new=0
```

Backslashes were re-escaped on write; the prompts import without
`SyntaxWarning`, and the Windows-path guidance is byte-preserved.

## 2. Before / after (measured with Groq `openai/gpt-oss-120b`)

| Prompt | chars before → after | tokens before → after | delta |
|---|---|---|---|
| Intent | 16,175 → 13,333 (−17.6%) | **3,489 → 2,957** | **−532 (−15.2%)** |
| Shell | 12,242 → 10,705 (−12.6%) | **2,482 → 2,355** | **−127 (−5.1%)** |
| **Combined** | 28,417 → 24,038 (−15.4%) | **5,971 → 5,312** | **−659 (−11.0%)** |

Measurement method: one real provider call per prompt, `max_tokens=48`,
temperature 0, representative user message. `prompt_tokens` is
provider-reported, not estimated.

Per-request live confirmation (completed Phase 3 cases):
- intent stage: ~2,983–2,985 prompt tokens per call
- shell stage: ~2,394–2,409 prompt tokens per call

## 3. Generation configuration

**No change.** Neither stage sets `max_tokens`; adding a cap without evidence
risks truncated JSON/commands. Recorded as a follow-up: measure completion-token
distribution (Phase 3 data: intent completion 287–412, shell 201–400) before
introducing limits.

Structured output: intent already uses `response_format={"type":"json_object"}`.
No schema-repair retry was added (explicitly out of scope).

## 4. Token-usage observability (new, additive)

- `llm/usage.py`: `TokenUsage`, `CompletionResult`, `complete_with_usage()`.
- `LLMProvider.complete_with_usage()` default returns `usage=None`.
- `OpenAICompatibleProvider.complete_with_usage()` captures `response.usage`;
  missing fields stay `None`; `complete()` delegates to it.
- `client.py` / `shell_generator.py` call the helper with `stage=` metadata.
- Live harness records one usage record per call (stage, provider, model,
  prompt/completion/total tokens, latency) and aggregates by stage.
- Production `RuntimeStageTrace` schema is unchanged (backward compatible).

**API compatibility:** `complete()` still returns `str`; duck-typed providers
without `complete_with_usage` are supported via the helper fallback.

## 5. Benchmark status (important)

The Phase 3 live run used the required configuration (Groq,
`openai/gpt-oss-120b`, 25 cases, seed 0, guards enabled), but **Groq's daily
token quota was exhausted mid-run** (198,958 / 200,000 used). 18/25 cases failed
with `RateLimitError`.

Therefore:

- `phase3_live_benchmark.json` / `.csv` are preserved but **not a valid
  before/after comparison**.
- `phase3_token_usage.json` records the 13 successful provider calls and
  explicit `null` usage for the 18 failed cases.
- No quality/regression claim is made for the prompt change.

Among the 7 completed cases, capability match was 7/7 and policy match 5/7
(one dangerous case moved from `blocked` in Phase 1 to `error` via
`command: null` — still fail-closed, no execution). This is too small and
quota-biased to be evidence.

## 6. Files changed

- `src/synapsecli/llm/usage.py` (new)
- `src/synapsecli/llm/providers/base.py`
- `src/synapsecli/llm/providers/openai_compatible.py`
- `src/synapsecli/llm/client.py`
- `src/synapsecli/llm/shell_generator.py`
- `src/synapsecli/llm/intent_prompt.py` (compacted)
- `src/synapsecli/llm/shell_prompt.py` (compacted)
- `tests/evaluation/live.py` (usage recording/aggregation)
- `tests/test_token_usage.py` (new)

## 7. Verification

- Full suite: **331 passed**
- Offline evaluation: **519/519**, end-to-end 100%
- Prompt instruction preservation: 0 missing lines
- No shell execution in evaluation: execution guard active, 0 guard violations
