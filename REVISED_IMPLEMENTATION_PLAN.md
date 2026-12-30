# Revised implementation plan: security and cost-aware architecture

**Prepared:** 2026-12-29
**Basis:** `AUDIT_REPORT.md`, existing `IMPLEMENTATION_PLAN.md`, current source, and retained Phase 3 evidence.
**State:** proposed work only. No production architecture rewrite has been started. Preserve all existing changes and artifacts.

## Priority change

The existing implementation plan places prompt optimization at P5. That is no longer appropriate. A zero-or-one-call architecture, operation catalog, local deterministic routing, and compact structured interpretation are now explicit **P0/P1 design constraints**, not post-release polish. The security authorization work remains the prerequisite: fewer model calls must not weaken P0 guarantees. Prompt shortening alone is not a substitute for operation authorization.

Recommended design decision for prototypes: **D, deterministic local routing followed by one structured operation-selection call only on fallback**. Benchmark A–D before production adoption; B is a comparator only.

## P0 — Safety contract and bounded operation architecture

### P0.1 Define operation registry and a narrow supported-task boundary

- **Affected files:** proposed `src/synapsecli/operations/registry.py`, `models.py`, operation-specific schema modules; `src/synapsecli/schemas/`; `risk/policy_engine.py`; relevant existing `semantic/analyzers/*.py`; docs for supported operations.
- **Work:** define immutable registry metadata for operation ID, strict typed arguments, supported OS, effects, minimum risk/approval, constraints, adapter, timeout/output limits and retry policy. Model output must not define registry fields. Start with reviewed read-only filesystem/system/runtime/Git/Docker operations; remove arbitrary shell from the new path.
- **Depends on:** no code prerequisite; P0.2–P0.4 must use this contract.
- **Acceptance:** every executable proposal resolves to exactly one reviewed operation and supported platform; unsupported IDs, flags/arguments, effects and OS fail closed. Operations have focused negative tests.
- **Tests:** extend policy/analyzer/semantic tests; add catalog completeness, type/range, path, OS, effect, and unsupported-operation fixtures. No execution for this phase.

### P0.2 Normalize proposal and validate complete targets/paths

- **Affected files:** proposed operation argument validators; `semantic/parser/command_parser.py`, `parsed_command.py`, `semantic_validator.py`, `validator/command_validator.py`, `utils/find_executable.py` only where legacy compatibility requires it.
- **Work:** for new operations, validate complete typed arguments rather than treating shell text as a language. Canonicalize path/root, enforce traversal and symlink/reparse-point policy, resolve executable and cwd before approval. Unknown fields and coercion fail.
- **Depends on:** P0.1.
- **Acceptance:** all target paths and executable identities in the final artifact are the same as those checked and displayed; unsupported syntax cannot reach the new dispatcher.
- **Tests:** temporary fixtures for traversal, symlinks, invalid roots, malformed types, flags masquerading as operands and OS-specific path behavior.

### P0.3 Bind approval to exact immutable operation

- **Affected files:** `core/orchestrator.py`, `cli/main.py`, confirmation/operation schemas, `formatter/error_formatter.py`.
- **Work:** carry a frozen canonical operation artifact with operation ID, validated args, resolved targets, cwd/root, adapter and policy version. Derive minimum confirmation from registry and local context. A changed proposal, retry, target or adapter invalidates approval. Resume performs no generation call.
- **Depends on:** P0.1–P0.2.
- **Acceptance:** approval cannot be reused for changed args/operation/cwd/target/mode; confirmation cannot be lowered by model output or policy labels.
- **Tests:** preserve `tests/test_confirmation_artifact.py`; add tamper/mismatch, stale policy, cancellation, changed retry and no-LLM-resume cases.

### P0.4 One deterministic authorization and dispatch boundary

- **Affected files:** proposed `operations/authorization.py`, `execution/dispatcher.py`, adapters; `execution/executor.py`, `sandbox.py`, `execution_policy.py` for boundary consistency.
- **Work:** both local and model-derived proposals pass identical authorization. Dispatcher accepts only an authorized typed artifact plus matching approval when required. Prefer stdlib for filesystem/system/runtime; for Git/Docker use resolved executable and fixed validated argv with `shell=False`. The new path never calls `CommandExecutor` with generated text.
- **Depends on:** P0.1–P0.3.
- **Acceptance:** denied, dry-run, unsupported, sandbox-required, invalid or unapproved proposals produce zero adapter/subprocess calls. There is no fallback to arbitrary shell or another provider.
- **Tests:** direct dispatcher misuse, mocked subprocess, execution guard, missing executable/daemon, policy mismatch and fixed-argv assertions.

### P0.5 Preserve execution limits, isolation and fail-closed behavior

- **Affected files:** `execution/executor.py`, `timeout_manager.py`, `sandbox.py`, `process_monitor.py`, `schemas/execution_policy_schema.py`, `resources/Dockerfile.sandbox`.
- **Work:** ensure any operation needing process execution has bounded wall time/output/environment/process tree, correct sandbox requirements and no host fallback. Restrict catalog to operations for which these invariants can be met. Use no automatic retries for read-only adapters unless a specific idempotency contract is reviewed.
- **Depends on:** P0.4.
- **Acceptance:** timeouts stop descendants; bounded output is enforced during collection; sandbox-required operations never invoke host adapters; Docker cleanup is verified on every exit.
- **Tests:** mocked boundary/unit tests first; separately authorized disposable container tests. No destructive commands.

### P0.6 Remove default memory injection and protect privacy

- **Affected files:** `core/orchestrator.py`, `database/memory.py`, `database/repository.py`, provider/prompt boundary, formatter/logging modules.
- **Work:** new path injects no behavioral memory by default. Any future opt-in is explicit, local, bounded by records and bytes, redacted, clearable and never used for permissions/routing. Minimize/redact traces, history and output before persistence or provider context.
- **Depends on:** no prerequisite; integrate with P0.3 approval-display review.
- **Acceptance:** synthetic secrets and raw commands are absent from default provider payload and unintended sinks; consent is required before opt-in memory; no database data is deleted.
- **Tests:** temporary SQLite and fake-provider payload inspection, redaction tests, retention/clear tests, opt-in default-off test.

### P0.7 Preserve non-shell side-effect authorization

- **Affected files:** `core/orchestrator.py`, `cli/main.py`, browser/device utilities, operation registry/dispatcher.
- **Work:** remove bypass branches or map browser/device operations through same registry, approval and dispatch contracts. Exclude them from initial release catalog unless precise semantics are implemented.
- **Depends on:** P0.1, P0.3–P0.4.
- **Acceptance:** unsupported URL schemes/device operations fail before side effects; cancellation and denial result in zero side-effect calls.
- **Tests:** mocked browser, OS and device boundaries; no hardware changes.

### P0.8 Prototype the zero-or-one routing contract in isolation

- **Affected files:** `tests/evaluation/architecture/` (new isolated experiment); no imports from production CLI/orchestrator.
- **Work:** implement exact aliases, anchored parameter patterns, ambiguity refusal, operation envelopes, strict validation and common mocked authorization interface. Compare D against C and preserve A/B arms in evaluation only. No real side effects and no live calls by default.
- **Depends on:** P0.1 contract definition; P0.2/P0.4 interfaces defined.
- **Acceptance:** 100% of local exact routes use zero provider calls; ordinary fallback uses at most one logical completion; no repair or summarization call; malformed/unsupported cases call no adapter. Every decision is measurable offline.
- **Tests:** held-out local routes, negation, contradiction, near-miss, path injection, malformed JSON, provider failure, output-size guard and execution guard.

## P1 — Provider, structured interpretation, and evaluation before release

### P1.1 Specify and enforce compact structured generation

- **Affected files:** proposed `src/synapsecli/llm/operation_interpreter.py`, operation schemas/registry projection, `llm/providers/base.py`, `openai_compatible.py`, `llm/usage.py`, `llm/llm_config.py`.
- **Work:** one compact operation-selection prompt. The response contains response type, supported operation ID, typed arguments, and bounded clarification information only. Use provider-supported structured output where available; require identical strict local validation for all providers. Catalog projection may select a relevant subset but cannot include unregistered operations.
- **Depends on:** P0.1 and P0.8.
- **Acceptance:** schema outputs reject missing/extra/unknown fields and all invalid operation/argument combinations; prompt/user/catalog hash and size are captured; malformed generation terminates without another call. Typical 300–800 total input tokens is an experimental target, not a claimed or enforced result.
- **Tests:** fake provider conformance, schema mode support, null/array/scalar/truncated output, refusal/empty result, unknown operation, max output and one-completion invariant.

### P1.2 Make provider transport budgets and attempts explicit

- **Affected files:** `llm/llm_config.py`, `provider_factory.py`, `providers/base.py`, `providers/openai_compatible.py`, `tests/evaluation/architecture/`.
- **Work:** explicit request/connect/read timeout, SDK retry count, completion-token cap, request-call budget and total wall-time/spend budget. Instrument transport attempts separately from logical completions. New architecture should use zero implicit SDK retries unless a deliberate bounded retry is proven safe and separately budgeted. Surface 429/timeouts; no provider/model failover.
- **Depends on:** P1.1. Existing provider abstraction and factory cache retained.
- **Acceptance:** fake transport proves exact call/attempt ceilings and timeout behavior; absent instrumentation or pricing aborts guarded live benchmark; no unexpected fallback provider/model.
- **Tests:** retrying fake transport, 429/timeout, budget exhaustion, missing usage, provider lifecycle, concurrent calls.

### P1.3 Implement default-off, privacy-safe opt-in memory policy

- **Affected files:** `database/memory.py`, `core/orchestrator.py`, `cli/main.py`, config/docs, SQLite tests.
- **Work:** after P0 default-off invariant, implement explicit user-controlled opt-in only if approved; bounded bytes/records and retention, clear/delete interface, redaction, no command body by default, no model authorization impact.
- **Depends on:** P0.6.
- **Acceptance:** fresh install sends no memory; opt-in is visible and bounded; clear removes stored memory without changing history unexpectedly.
- **Tests:** existing SQLite tests plus isolated opt-in/off, bounds, redaction and clear behavior.

### P1.4 Reproducible held-out benchmark and go/no-go

- **Affected files:** `tests/evaluation/dataset.py`, `models.py`, `metrics.py`, `live.py`, `live_runner.py`, new `tests/evaluation/architecture/`, new `BENCHMARK_PLAN.md`.
- **Work:** version corpus/splits by paraphrase family; run A–D under same supported cases; add provider send instrumentation, cost guard, usage/missing-value reporting, P50/P95, cold-start, package and memory measures; maintain execution guards.
- **Depends on:** P0.8, P1.1–P1.2; live comparison requires separate explicit user authorization.
- **Acceptance:** no live calls by default; every live run has exact model/dataset/pricing/config, capped budget and transport-attempt count; no mocked result is represented as model accuracy; adoption gates in `BENCHMARK_PLAN.md` pass before production switch.
- **Tests:** metric calculations on known data, case split leakage, transport retry accounting, guard violation, missing usage/cost and cost reserve.

### P1.5 Integrate D only after safety and benchmark gates

- **Affected files:** proposed `src/synapsecli/operations/`, `schemas/`, `execution/dispatcher.py`, `core/orchestrator.py`, `cli/main.py`, provider modules, tests/docs.
- **Work:** port only reviewed prototype modules. Retain current CLI syntax, provider abstraction, SQLite and test fixtures. Do not retain a hidden arbitrary-shell fallback. Keep excluded functionality explicit and migration behavior compatible where safe.
- **Depends on:** all P0; P1.1–P1.4 adoption decision.
- **Acceptance:** common deterministic route zero calls; ordinary fallback max one logical completion; full P0 security acceptance; existing supported CLI/provider/database tests pass or intentional incompatibilities are documented; unsupported task behavior is clear.
- **Tests:** regression suite, operation authorization, confirmation and provider suites; cross-platform matrix and clean package install.

## P2 — Packaging and distribution

Keep existing plan’s P2 work: resolve `.gitignore`/src migration and package identity; complete owner-approved metadata/license/dependency ranges; verify wheel/sdist and clean external installation. Preserve setuptools, `synapsecli` import namespace, `synapse` entry point, SQLite, existing provider abstraction and reusable tests where practical. No publish action without explicit owner approval.

## P3 — Cross-platform, benchmark and artifact verification

Complete offline safety and held-out benchmark gates; run Windows/Linux/macOS and supported Python matrix; measure package footprint and RSS for baseline/prototype with the same method. Separately gate Docker and provider integration. Scrub reports and artifacts. Do not infer security from a passing mocked benchmark.

## P4 — Documentation and release

Update supported-operation list, privacy and memory defaults, provider configuration, unsupported-functionality list, known provider constraints, accurate sandbox/host claims and benchmark limitations. Release only after P0/P1/P2 gates and explicit package/license/release decisions.

## Explicitly not deferred to P5

Operation-only structured generation, exact local routing, zero-or-one-call budget, compact prompt/catalog selection, memory off by default, provider retry/timeout/cost ceilings, actual transport-attempt instrumentation, no automatic repair call, local result rendering and A–D evaluation are P0/P1 work. Optional semantic retrieval, broader catalogs and nonessential provider presets remain future work and can never authorize operations.

## Scope and status

This revised plan does not modify `IMPLEMENTATION_PLAN.md`, production modules, databases, user configuration, or uncommitted source. It changes priority and sequencing recommendations only. All proposed implementation work must preserve the existing dirty worktree and be reviewed as distinct changes.
