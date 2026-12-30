# Cost-aware architecture optimization report

**Prepared:** 2026-12-29
**Scope:** current working-tree source and retained evaluation artifacts. Design and evidence only; no production implementation or live provider call was made.

## Executive result

Adopt **D: deterministic local routing followed by one structured operation-selection request only when needed** as the experiment target. Keep all four architectures in the evaluation. Do not adopt combined shell-string generation (B) as the target: it saves a request but retains arbitrary shell synthesis and gives up an independently generated intent signal without creating a trustworthy authorization boundary.

The proposed flow is:

```text
request -> exact local route? -- yes --> typed operation -> common deterministic authorize/dispatch
                         |
                         no
                         v
       one compact structured interpretation -> strict local validation
                         |
                         v
       same deterministic authorize/dispatch -> local result rendering
```

This is a recommendation for an isolated prototype, not a claim that the new catalog, routing precision, model accuracy, or latency has been implemented or measured.

## Current request path and payload

`src/synapsecli/core/orchestrator.py::process_query` currently reads behavioral memory, sends the enriched query to `generate_command`, runs deterministic intent policy, and for a shell request calls `generate_shell_command` with the returned `IntentSchema`. The second user message contains detected OS plus serialized intent JSON. `generate_shell_command` may be called again after a classified execution failure; the local retry loop is bounded to two repairs. The AI-answer path is one call, while local policy blocks/clarifications can stop after intent. Confirmation resume makes no generation calls.

Current live payload shape:

| Stage | System message | User message |
|---|---|---|
| Intent | `INTENT_SYSTEM_PROMPT` (including instructions, schema guidance and examples) | `[OS: <detected OS>]\n[MEMORY: <JSON, when available>]\n<original query>` |
| Shell | `SHELL_SYSTEM_PROMPT` (including instructions and examples) | `[OS: <detected OS>]\n[INTENT: <IntentSchema JSON>]` and, for repair, stderr and exit code |

The provider uses one configured OpenAI-compatible client. `complete_with_usage` records a logical completion and `OpenAICompatibleProvider` returns provider-reported usage when available. The current instrumentation does not count HTTP transport attempts made by the SDK internally.

### Payload-size evidence

Measured locally from the imported current prompt constants, without a provider:

| Payload component | Current measured size | Token count |
|---|---:|---|
| Intent system prompt | 13,333 characters; 13,377 UTF-8 bytes; 437 logical lines | No local estimate |
| Shell system prompt | 10,705 characters; 10,749 UTF-8 bytes; 276 logical lines | No local estimate |
| Example intent user message (`[OS: windows]` + 35-character query) | 49 characters | No local estimate |
| Example shell user message (OS plus a 261-character serialized intent) | 285 characters | No local estimate |
| Schema/example subset of either prompt | Embedded in the system prompt; no segment-level tokenization available | No segment-level count |
| Injected memory | Up to five records; contents are serialized in the intent user message. Command length is not bounded by `get_memory_context` | Not measurable for the sampled live run; memory was stubbed to `None` |

`tiktoken` was not installed in the existing environment. No character-to-token conversion is used or presented as a token measurement. The existing retained prompt-size record reports **2,957 prompt tokens for the intent request** and **2,355 for the shell request** in one-call-per-prompt measurements using Groq `openai/gpt-oss-120b`; these are provider-reported request totals for representative messages, not isolated system-prompt or schema/example counts. The prompt compaction report records the request setup (`max_tokens=48`, temperature 0); its values are historical, not a new run.

### Provider-reported request usage and latency

`tests/evaluation/results/phase3_token_usage.json` is an actual historical provider artifact. It records 25 selected cases, of which 7 completed end-to-end and 18 encountered quota-related `RateLimitError`; the retained usage file has 13 successful logical completion records (8 intent, 5 shell), all with provider usage. It is quota-biased and cannot establish model accuracy or a representative service latency.

The five completed cases that reached both ordinary stages reported:

| Measure | Intent stage | Shell stage | Combined per shell request |
|---|---:|---:|---:|
| Mean provider input tokens | 2,983.0 | 2,398.2 | 5,381.2 |
| Mean provider output tokens | 304.4 | 270.0 | 574.4 |
| Mean reported stage latency | 19,598 ms across 8 intent calls overall | 13,203 ms across 5 shell calls overall | Not a reliable end-to-end mean; paired sample is only five cases |

Combined token means above are computed from the five retained paired case records, not inferred from prompt characters. One of the five had 400 shell completion tokens. The overall artifact reports 35,857 input and 3,632 output tokens over 13 calls, with a mean logical-call latency of 17,139 ms. Retained stage trace data reports intent-generation P50 23,481 ms/P95 24,942 ms over 8 observations and shell-generation P50 10,473 ms/P95 22,699 ms over 6 observations; the stage count differs from usage-call count due to pipeline/repair behavior. These tiny, quota-limited samples are descriptive only.

The saved live report’s 25-request wall-clock P50 of 239 ms and P95 of 42,670 ms include 18 fast failures after quota exhaustion. They must not be presented as healthy end-to-end latency. Offline benchmark timings are mocked pipeline timings, not model latency.

### Retries, transport calls, and cold start

- The installed OpenAI SDK version observed was 2.41.0; an instantiated default client reported `max_retries=2`. Thus a logical completion may generate up to three HTTP attempts under SDK policy. This is a configured upper bound, **not an observed retry count**.
- The harness records 13 logical completion usage records. Neither the retained artifacts nor current provider instrumentation expose actual HTTP attempts/retries, so actual transport-attempt count for those calls is unavailable.
- The current orchestrator permits an intent completion, a shell completion, and up to two shell repair completions for a retry-eligible shell request: at most four logical completions. With the observed SDK default, the theoretical transport-attempt ceiling is 12, absent future budget changes. This is an upper bound, not a measured request.
- A local provider-free `synapsecli.cli.main` help invocation was timed in seven fresh Python processes in the existing Windows environment. Observed wall times were 1,299, 1,167, 1,175, 1,001, 1,075, 1,065, and 1,028 ms; median **1,075 ms**. This includes interpreter start, import, and help rendering, but is not an installed-wheel test or a cold-machine measurement.

### Cost calculation (explicit price basis)

Groq’s model catalog, retrieved 2026-12-29, lists `openai/gpt-oss-120b` at **$0.33 per million input tokens** and **$0.71 per million output tokens**: [Groq supported models and pricing](https://console.groq.com/docs/models). Applying that listed price to the five paired historical cases gives:

```text
(5,381.2 input tokens * $0.33 + 574.4 output tokens * $0.71) / 1,000,000
= $0.002184 per observed paired request (rounded)
```

This is an illustrative price calculation on a five-case, quota-biased historical sample. It is not a current quote, a per-user bill, a general cost prediction, or a measured saving. Provider prices, cached-token rates, account tiers and billing rules can change. For other models/providers use the explicit formula `input_tokens * input_price_per_token + output_tokens * output_price_per_token`; if the applicable price is not known and recorded, report cost as unavailable rather than zero.

## Architecture comparison

| Architecture | Calls on ordinary supported request | Advantages | Limitations / risk | Decision |
|---|---:|---|---|---|
| A. Existing intent then shell | 2, plus up to 2 repair completions | Preserves current flow and broad generated-shell coverage; existing offline tests and provider abstraction apply | Large prompts, serial latency, model-generated shell strings, model risk labels, unsafe execution boundary findings in `AUDIT_REPORT.md`; second call is not authorization | Baseline only |
| B. Combined intent and shell | 1, plus possible repair | Removes one serial logical completion; one response can carry intent and command | Still generates arbitrary shell; one response controls both classification and command; no independent authorization; combined schema/prompt may stay large; failures still need deterministic rejection | Comparison only; not recommended |
| C. Structured operation and arguments | 1 | No shell-string synthesis; typed arguments map to reviewed adapters; one compact schema can represent intent and executable plan | Every request still pays for inference; operation selection can be wrong; strict local validation/authorization remain mandatory; unsupported tasks are refused | Strong comparator |
| D. Local routing then structured operation | 0 for exact local matches; 1 for interpretation fallback | Meets zero-or-one call objective; deterministic common cases; avoids asking model to synthesize a command; preserves common authorization | Coverage depends on safe routing; unsafe/overbroad local patterns can misroute; fallback prompt/catalog still costs tokens; catalog narrows currently accepted functionality | Recommended experiment target |

Detailed, evidence-backed comparisons belong in `BENCHMARK_PLAN.md`. No mocked benchmark result is model-accuracy evidence.

## Measured, unmeasured, and next evidence

**Measured or directly observed**

- Current provider payload structure and prompt constant character/byte sizes.
- Historical provider-reported token usage and logical-call/stage latency in retained Phase 3 artifacts.
- Current OpenAI SDK retry default in the installed environment.
- Local Python/help cold-process timings under the stated setup.
- Prompt system constants and Pydantic schemas; no production source was changed.

**Not measured / unavailable**

- Isolated token counts for system prompts, embedded examples, schemas, memory and user content.
- Actual SDK HTTP-attempt/retry counts, including failures.
- A representative current live end-to-end baseline, P95 with enough observations, or live performance for architectures B–D.
- Live accuracy, local-route precision/coverage, task coverage of a new catalog, package-size delta, peak memory, and any architecture-specific cost or saving.
- Token/cost figures for other providers or models.

Next measurement should use the guarded runner and versioned held-out dataset, instrument actual transport sends, retain missing usage as null, and report provider/model/pricing snapshot and all failures. Live execution remains prohibited in this work; no credentials were read or used.

## Security and rollout implications

The existing audit documents confirmed failures where shell text can reach an interpreter despite incomplete validation, execution policy can be bypassed at direct executor boundaries, confirmation can be inherited by a changed repair, and remembered command text can be sent to a provider. A simpler prompt is not a remediation for those findings.

Every request—whether local or model-interpreted—must become the same strict typed proposal and enter one deterministic authorization/approval/dispatch path. The model cannot set operation support, risk, OS, approval, shell, execution mode or retry policy. There must be no arbitrary generated shell fallback in the new default path. Immutable approval, canonical path checks, sandbox requirements, redaction, bounded execution and fail-closed semantics remain P0 gates. Memory must be disabled in the default request path; any opt-in must be bounded, redacted, local, documented, and consented to.

No production code, existing source, database, or uncommitted work was changed for this report.
