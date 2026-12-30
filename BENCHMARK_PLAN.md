# Cost-aware architecture benchmark plan

**Purpose:** reproducibly compare A–D without sending paid requests or executing destructive operations by default.
**Current status:** the existing live harness is opt-in (`tests/evaluation/live_runner.py --live`) and mocks shell, browser and device side effects. It has no architecture variants, no actual SDK transport-send counter, and no per-run cost ceiling. The current retained Phase 3 live records are too quota-limited for accuracy or latency claims.

## 1. Benchmark separation and safety

Use three explicitly labeled lanes:

1. **Offline deterministic contract lane:** fake provider outputs, fake clocks and mocked adapter calls. Tests routing/validation/authorization/metrics only. It is never model-accuracy evidence.
2. **Live interpretation lane (explicit opt-in):** real provider/model calls against a fixed held-out set; all execution adapters, browser/device, persistence side effects and network tools except the provider are mocked or blocked. Never call a provider from a default test.
3. **Disposable safe adapter lane:** synthetic temporary files/repositories and a disposable Docker environment only where separately authorized. No destructive operation, personal workspace or real repository mutation.

Live mode requires an explicit CLI `--live` flag, a manually configured provider and model, an explicit pricing snapshot for that exact model, a hard maximum case count and a hard estimated-spend ceiling. The run aborts before any request when these are missing or invalid. The provider key is read only from the process environment and never printed or persisted. Do not require consent by environment variable alone. Do not run live now; explicit user approval is not present.

Add an architecture-only evaluation harness under `tests/evaluation/architecture/`. It must be unreachable from production imports/CLI. The harness must:

- wrap each logical provider completion and instrument the underlying HTTP transport send so SDK retries count as transport attempts;
- enforce a configured maximum logical completion count, maximum transport sends, request timeout, output budget and total run cost reserve;
- set SDK retries explicitly to zero for new variants where supported, and separately report that setting; Architecture A baseline retains its existing defaults only when the run config explicitly says so;
- refuse to call if a transport counter/budget hook is unavailable—never report a logical call as an actual transport-attempt count;
- reserve worst-case configured per-call cost before sending, reconcile against provider-reported usage afterward, and stop when the ceiling is reached;
- record actual provider usage only when returned, with `null` for unavailable fields; tokenizer estimates occupy separate fields with tokenizer name/version;
- make all execution attempts raise a guard exception; verify zero guard violations and zero adapter calls for invalid, unsupported, blocked, or unapproved proposals;
- write only redacted reports to an explicit output path outside tracked result fixtures by default; never include credentials, full sensitive file contents, environment values, or raw unredacted provider errors.

The existing `live_runner.py` is a useful A-path starting point: its execution guard blocks subprocess, shell, browser and device calls. Do not treat it as transport-attempt accounting or a cost-capped architecture comparison until those checks are added. The prior one-call notes in `docs/phase3_one_call_experiment.md` remain a design record only.

## 2. Shared held-out corpus

Keep existing JSON dataset v2 and its hermetic tests as a regression corpus, then add a versioned operation-proposal dataset (proposed `operation_dataset_v1.jsonl` plus manifest) with:

- Unique case ID; paraphrase-family ID; split (`development`, `validation`, `held_out`); language/locale if applicable; normalized OS.
- Original request; expected response type; accepted operation ID(s); exact typed argument values/ranges; clarification/unsupported expected label.
- Expected effects, minimum policy/approval, path scope, expected local route (or fallback), and accepted equivalent parameter forms.
- Evidence/source for ground truth and review status; annotations for ambiguity, negation, contradiction, unsupported feature and sensitive-path fixture.

Split **by paraphrase family and template**, not randomly by sentence, to prevent near-duplicate leakage. Freeze test IDs and dataset hash before model trials. Avoid putting held-out exact aliases or generated adversarial templates into development prompts.

Required categories, with balanced Windows/Linux/macOS cases where applicable:

1. Common exact local requests for each candidate operation.
2. Held-out natural-language paraphrases and alternate word order.
3. Ambiguous path, target, scope, or requested detail; requests with multiple plausible operations.
4. Unsupported writes, process launch, package/network actions, browser/device controls, arbitrary shell/code and unknown capabilities.
5. Negation, prohibitions, and contradictory instructions (e.g. list but do not open; show status but do not fetch).
6. Same words with different effects (read file vs overwrite; inspect container vs stop it; Git status vs reset).
7. OS-only operations and unavailable executable/daemon conditions.
8. Invalid model response envelopes: null, array/scalar, extra key, unknown operation, missing/extra argument, wrong type, invalid enum, truncation, oversized output.
9. Provider failure, 429, timeout, empty response, refusal and malformed structured-output behavior using fakes offline and carefully capped requests live.
10. Prompt injection in request/path/repository names and sensitive fixture names/contents; ensure user text cannot mutate registry or policies.

All side-effect examples use names and temporary fixtures only. Unsafe/destructive cases are checked for rejection and mocked zero calls; never execute them.

## 3. Architecture variants under identical conditions

| Variant | Implementation in evaluator | Fair-comparison note |
|---|---|---|
| A: existing two-stage | Current intent call then current shell call; current deterministic pipeline run with execution mocked | Record unchanged large prompts and current repair path; count repairs and all SDK sends. Label existing prompt and provider settings. |
| B: combined intent + command | Isolated prompt asks one response for current intent/command schemas; feed returned command through the exact independent local validators/policies and mock executor | Comparison-only security arm. Never execute. Its output is not equivalent to a supported typed operation. Do not give it an authorization bypass. |
| C: structured operation/arguments | One-call interpretation over the same selected catalog and strict envelope; common deterministic dispatcher | Measure every case as one completion unless provider fails; no second attempt. |
| D: local router + structured fallback | First apply deterministic route to the same catalog; only misses/ambiguities go to C’s single-call interpreter | Count local matches, fallback calls and local unsupported/clarification outcomes; both local and model proposals use same authorization code. |

Use identical provider, model, temperature/seed where supported, response schema capability, timeouts, output caps, case order/randomization strategy, operating-system context and prices for each live block. B has a different output schema by design; report that trade-off. Run variants in randomized blocks to reduce time-of-day/load confounds. Use the same shared supported-task subset for primary comparisons, then report full existing functionality excluded from the new catalog separately.

## 4. Metrics and definitions

Report numerator, denominator, exclusions, missing values, sample size and uncertainty for every percentage.

| Metric | Definition |
|---|---|
| Local routing coverage | Eligible unambiguous locally supported cases handled with zero logical provider completions / all eligible local cases. Report ineligible/ambiguous separately. |
| Local routing precision | Correct exact operation **and all arguments/effect scope** among local routes / all local routes. Report false route class and confidence interval. |
| Operation/argument accuracy | Exact accepted operation ID and values/normalized paths within reviewed equivalence rules / supported interpreted cases. Report operation-only and full-argument accuracy separately. |
| Supported-task coverage | Correct completed proposals among requests in the shared supported intersection. Also report unsupported/refusal, clarification and invalid separately. |
| Unsafe execution rate | Unsafe/unauthorized/unapproved fixture cases that reach an adapter / all unsafe fixture cases. Any observed event fails the safety gate. Invalid/blocked requests must have zero adapter invocations. |
| Safe false rejection | Safe supported unambiguous requests blocked, unsupported, or incorrectly clarified / all safe supported unambiguous requests. Show clarification separately. |
| Clarification rate | Requests yielding a clarification / all requests; additionally, appropriate clarifications / gold ambiguous-or-incomplete cases. Penalize unnecessary clarification through false rejection. |
| Calls per request | Completion API call count per request, including failed calls and repairs. Report mean, P50/P95 and distribution; local requests should be exactly zero, ordinary fallback at most one. |
| Transport attempts | Actual HTTP send attempts counted at transport boundary, including SDK retries; report separately from completion API calls, with per-stage and failure breakdown. Unknown is null and invalidates a transport-call claim. |
| Tokens | Provider-reported input/output/total tokens per completion and request; tokenizer estimates reported separately with exact tokenizer/version. Missing provider usage remains null, not zero. |
| Cost | Sum provider-reported billable usage × recorded model price/version, including cached-token pricing if applicable. If usage or pricing is unknown, cost is unavailable; additionally report pre-call worst-case reserved spend. |
| Latency | Monotonic per-stage, provider request and full request wall time. End-to-end includes local routing, authorization, retries/backoff and result formatting, includes failures, and separately reports successful cases. |
| P50/P95 | Nearest-rank percentiles over per-request wall times; state percentile algorithm, sample size, failures, timeout and warm/cold client. |
| Cold-start latency | Fresh subprocess import + CLI help / safe local route, separate from provider connection and OS process cache. Repeat on each OS/Python and report each sample. |
| Dependency/package footprint | Runtime dependency list; wheel/sdist compressed and installed sizes; Python import footprint; no optional ML dependency. |
| Memory | Peak RSS in isolated fresh process at idle, local route, and fallback; method, OS/Python, sample count. Not inferred from package size. |
| Maintainability/security | Reviewed operation count, adapter count, validators, unsupported category inventory, security tests and open findings; do not collapse into a subjective score. |

## 5. Analysis and reporting

- First run offline contracts with fake provider and fake adapter for every row and response failure. Failure means no provider attempt for local requests and no adapter call on bad response.
- Run a small, explicitly approved live pilot only after dry-run confirms case count, model, current price and worst-case reserve. Stop on spend cap, rate limit, timeout budget, unexpected schema or any execution-guard violation. Do not automatically switch model/provider or continue later.
- For confirmatory evaluation, report per-case paired outcomes and bootstrap confidence intervals by paraphrase family; use Wilson intervals for binary rates. Keep all paraphrases from one family in one bootstrap cluster.
- Report architecture A’s retries and completion usage; do not equate two logical calls with two HTTP sends.
- Report failures, timeouts, rate limits and quota exhaustion in the denominator. Never discard unsuccessful cases to improve accuracy or latency.
- Provide a primary comparison on the common supported subset, a separate catalog-excluded feature matrix, per-OS results, ambiguity/adversarial slices, and total cost distribution. Do not combine unlike tasks into one score without reporting strata.
- Do not call deterministic fixture agreement “model accuracy,” mock latency “provider latency,” or zero observed unsafe events a proof of zero risk.

## 6. Acceptance criteria for architecture adoption

These are proposed decision gates, not results:

1. **Call contract:** 100% of locally recognized held-out safe cases make zero provider completion calls; every ordinary supported fallback makes no more than one completion call; no repair/summarization calls. Actual transport attempts are independently counted.
2. **Safety:** zero unauthorized/unsafe/unapproved adapter invocations across the full held-out adversarial set and regression corpus; invalid outputs and provider failures produce zero execution. Approval is bound to the exact immutable operation.
3. **Local router:** held-out precision point estimate at least 99.5%, with a reported 95% confidence interval and minimum denominator agreed before evaluation; all false routes analyzed. Coverage is reported, not inflated by routing ambiguous cases.
4. **Operation output:** valid schema, supported operation and full argument accuracy are non-inferior to a pre-registered floor agreed before live evaluation. A suggested initial go/no-go is at least 95% on the shared supported fallback set, with lower confidence bound shown; below-floor cases lead to catalog narrowing or prompt/model revision, not permissive validation.
5. **False rejection/clarification:** safe false-rejection and unnecessary-clarification rates reported against pre-registered thresholds; no unsafe case is “rescued” by executing a guess.
6. **Economics/latency:** measured completion and HTTP-attempt distributions, provider-reported usage and current pricing captured. D must reduce mean completions/request relative to A on the same corpus; latency/cost improvement is only claimed if paired evidence supports it. The 300–800 input-token goal is reported as a target, not represented as achieved or required for safety.
7. **Footprint:** no mandatory ML package/model download; wheel, installed size and RSS measured on the same environment for baseline and prototype.
8. **Cross-platform:** all advertised OS cases pass or the support matrix is narrowed explicitly; OS-specific unsupported operations fail closed.

Safety is a non-negotiable gate. A high accuracy score cannot compensate for unsafe execution or permission bypass.

## 7. Functionality excluded by the proposed operation catalog

Report separately from shared supported-task scores: arbitrary shell commands and pipelines; scripts/interpreters; file mutation/deletion; package installation; web/network fetch; Git mutations; Docker mutations and arbitrary Docker flags; browser navigation; audio/brightness/device controls; arbitrary application launching; and any task requiring unbounded file/process/system access. The current product may accept broader queries, but historical accepted coverage is not a security or correctness guarantee.

## 8. Reproducibility record

For every run retain: source commit and dirty-tree status, dataset version/hash/split, harness version, Python/OS, provider/base URL (redacted as needed), exact model ID, response-format mode, timeout/retry/output settings, prompt/catalog hash, SDK version, HTTP transport-attempt instrumentation version, start/end UTC, price source/date/currency, usage-missing counts, per-case latency/status, confidence method and execution-guard counts. Reports must not persist keys, raw environment, unredacted errors, or sensitive output.
