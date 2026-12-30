# Synapse CLI implementation plan

Prepared 29 December 2026 from the current working tree. This plan proposes changes. Application source, existing databases, secrets and uncommitted work remain untouched by the audit. Issue IDs refer to `AUDIT_REPORT.md`.

Complete P0 before treating generated commands as suitable for public execution. Work on packaging can proceed independently, but publishing depends on security and runtime acceptance. Changes to scope, package identity and license require an explicit owner decision before implementation reaches those decisions.

## P0 — Critical correctness and security fixes

### P0.1 Establish a deterministic supported operation contract

- Affected files include `src/synapsecli/schemas/intent_schema.py`, `command_schema.py`, `risk/policy_engine.py`, `execution/execution_policy.py`, `semantic/analyzers/*.py` and a small operation definition module if required.
- Required changes resolve S01, S03, S07 and S08. Define typed operations, argument constraints, deterministic effects, minimum approval and execution support per OS. Model risk and confidence can increase scrutiny but cannot grant authorization. Start with a bounded read-only release catalog. Require both supported status and a matching authorized operation.
- Dependencies are none. Decide the initial supported operations before extending analyzers.
- Acceptance requires every permitted command to map to a reviewed operation. Arbitrary interpreter/script payloads, unknown flags and unsupported package operations must fail closed.
- Relevant tests include analyzer, semantic pipeline and policy tests, plus false-read classification cases, `supported=False`, contradictory model labels and equivalent safe operations.

### P0.2 Validate complete syntax and resolved operands

- Affected files include `semantic/parser/command_parser.py`, `parsed_command.py`, `semantic_validator.py`, `validator/command_validator.py` and `utils/find_executable.py`.
- Required changes resolve S02, S04 and S09. Restrict grammar to supported forms, reject unparsed trailing text and malformed quoting, and validate every allowed pipeline/expression stage. Resolve shell, executable, cwd and path operands before authorization. Enforce canonical workspace boundaries and a defined symlink/reparse-point policy.
- Dependencies include P0.1.
- Acceptance requires unsupported chaining, redirection, expansion and alias behavior to be rejected before dispatch. The artifact shown to the user must equal the final execution artifact. `$USERNAME` must remain semantically correct.
- Relevant tests include parser and command-safety regressions, temporary-directory traversal/symlink cases, protected-path normalization and harmless compound-command probes with execution mocked.

### P0.3 Bind approval to an immutable execution artifact

- Affected files include `core/orchestrator.py`, `schemas/command_schema.py`, `cli/main.py` and `formatter/error_formatter.py`.
- Required changes resolve S03–S05. Combine all confirmation requirements conservatively. Carry a frozen normalized plan with exact arguments, cwd, targets and execution mode. Remove transformations after approval. Invalidate approval whenever a retry changes the artifact.
- Dependencies include P0.1 and P0.2.
- Acceptance requires a LOW-risk model result with `requires_confirmation=True` to pause. Approval cannot transfer to a different operation, target or command. In-process resumption must not call the LLM again for the initial approved artifact.
- Relevant tests include `tests/test_confirmation_artifact.py`, changed-command repair, denial/cancellation, stale artifacts and repeated approval attempts. Any persisted/public artifact interface also needs integrity, expiry and replay tests.

### P0.4 Enforce authorization at execution boundaries

- Affected files include `execution/executor.py`, `sandbox.py`, `execution_policy.py`, `schemas/execution_policy_schema.py` and the orchestrator dispatch branch.
- Required changes resolve S01 and S06. Validate allowed/dry-run/sandbox-required invariants immediately before spawning. Accept approved typed operations through one dispatcher. Prefer direct argv execution for supported programs and explicitly controlled adapters for shell-only commands.
- Dependencies include P0.1–P0.3.
- Acceptance requires denied and dry-run requests to produce zero process calls. A sandbox-required operation must never reach host execution, including on initialization or runtime failure.
- Relevant tests include direct executor misuse, malformed policy/artifact pairs, mocked subprocess calls, missing Docker and failed sandbox-image creation.

### P0.5 Bound child processes, output and environment

- Affected files include `execution/executor.py`, `timeout_manager.py`, `schemas/execution_schema.py` and `schemas/execution_policy_schema.py`.
- Required changes resolve S10. Apply a minimal environment and explicit cwd. Enforce stdout/stderr byte limits while reading. Terminate process trees on timeout/cancellation using reviewed OS-specific mechanisms. Preserve useful bounded partial output and accurate termination flags.
- Dependencies include P0.4.
- Acceptance requires child processes to be cleaned up, secret-marker environment values to be absent, bounded memory use and correct timeout/output-limit results.
- Relevant tests include large-output fakes, a harmless sleeping descendant in temporary isolation, cancellation and Unicode/output decoding on each OS. Keep destructive commands out of host tests.

### P0.6 Make Docker isolation explicit and cleanly disposable

- Affected files include `execution/sandbox.py`, `process_monitor.py`, `resources/Dockerfile.sandbox` and `docs/docker.md`.
- Required changes resolve S11 and S12. Track a unique container identity, forcibly clean up on every terminal path, impose PID and privilege restrictions, and mount only required inputs. Reject incompatible shell/platform requests. Detect daemon readiness separately from CLI presence. Document the fixed network/read-only policy and its supported tasks.
- Dependencies include P0.4 and access to a disposable Docker test environment.
- Acceptance requires no remaining container after timeout, no host fallback, denied networking/writes outside allowed scratch space and no ability to read an unrelated secret fixture outside the selected input set.
- Relevant tests include Docker argv unit tests, image-resource tests and real container integration for timeout, processes, mount boundaries and architecture compatibility.

### P0.7 Protect secrets and terminal output

- Affected files include `database/repository.py`, `database/memory.py`, `llm/client.py`, `shell_generator.py`, `providers/openai_compatible.py`, all formatter modules and `core/orchestrator.py`.
- Required changes resolve S13, S14 and C03. Add a redaction boundary before logs, history, traces and provider memory. Make behavioral memory opt-in and bounded. Render user/model/process content literally, filtering terminal control sequences. Redact credential-bearing URLs and errors.
- Dependencies include none for redaction, with P0.3 required for approval display verification.
- Acceptance requires synthetic secret markers to remain absent from every diagnostic, persisted record and outbound memory payload. Supported literal commands must display without Rich markup changing their meaning.
- Relevant tests include nested secret data, URL userinfo/query credentials, provider exceptions, raw JSON errors, ANSI/OSC/markup strings and bounded retention behavior in a temporary database.

### P0.8 Apply authorization to non-shell side effects

- Affected files include `core/orchestrator.py`, `cli/main.py`, `utils/windows_volume.py` and `windows_brightness.py`.
- Required changes resolve S15 and the device authorization portion of C05/C06. Route browser/device effects through the same operation dispatcher. Validate URL schemes and numeric ranges. Remove unconditional side effects from response generation.
- Dependencies include P0.1, P0.3 and P0.4.
- Acceptance requires unsupported URL schemes and device operations to fail before any side effect. Cancellation must suppress browser, keypress and subprocess calls.
- Relevant tests include mocked webbrowser/ctypes/subprocess boundaries, percent-encoded searches, invalid and boundary numeric values, and Windows-only feature availability.

### P0.9 Make repairs safe after partial failures

- Affected files include `core/orchestrator.py`, `llm/shell_generator.py` and operation/policy schemas.
- Required changes resolve S05. Keep repair generation separate from re-execution. Maintain local attempt counts and classify whether an operation can have partially completed. Permission failures must not automatically widen authority. Reapprove changed artifacts and enforce a total request budget.
- Dependencies include P0.3–P0.5.
- Acceptance requires a mutation followed by an error to avoid automatic duplicate mutation. The repair count cannot be changed by returned model JSON. Every approved repair traverses the same gates.
- Relevant tests include bounded repeated errors, fake model retry counters, partial effects, altered capabilities, required approval on changed repairs and a no-repair path for nonretryable failures.

## P1 — Functional completeness

### P1.1 Normalize all provider and JSON failure outcomes

- Affected files include `llm/client.py`, `shell_generator.py`, `utils/json_utils.py`, `providers/openai_compatible.py`, `llm/errors.py` and schemas.
- Required changes resolve C01/C02. Validate a bounded object response before reading keys or normalizing fields. Handle empty choices, null content, refusals, wrong types and truncated JSON. Return consistent typed errors and redact payloads.
- Dependencies include P0.7 for final error presentation.
- Acceptance requires arrays, null, scalars, invalid field types and oversized output to produce controlled failures with zero execution.
- Relevant tests include fake provider envelopes, structured-output tests, invalid response cases and CLI error formatting.

### P1.2 Define provider transport budgets and configuration

- Affected files include `llm/llm_config.py`, `provider_factory.py`, `providers/openai_compatible.py` and `cli/main.py`.
- Required changes resolve C02, C10 and S14. Set explicit timeout, retry and output budgets, identify rate limits separately, validate configured endpoints and define dotenv discovery scope. Preserve per-provider credential precedence and close owned clients on shutdown. Make provider option support explicit.
- Dependencies include P1.1 and P0.7.
- Acceptance requires bounded calls/latency for 429, timeout and server-error simulations, no credential leakage, clean missing-key/model errors and no silent provider change.
- Relevant tests include provider lifecycle/config tests with fake clients, concurrent cache access, credential precedence and a small opt-in live smoke per claimed provider.

### P1.3 Finish CLI behavior and supported feature scope

- Affected files include `cli/main.py`, `__init__.py`, formatters, `utils/os_detect.py`, Windows utilities and their tests.
- Required changes resolve C04–C06, C11 and C12. Add version handling and documented exit codes. Implement precise device semantics with bounds or remove unsupported set/mute/brightness operations from the release scope. Detect unavailable shells and unsupported OS explicitly, bind generated shell selection to the approved platform, and structurally resolve launch targets before approval.
- Dependencies include P0.8 and P1.1.
- Acceptance requires help/version/config without credentials or Docker, nonzero execution/generation failure exits, literal approved commands and accurate advertised device behavior.
- Relevant tests include Typer CliRunner cases, external subprocess entry-point tests, zero/negative device values and OS/shell availability tests. Actual hardware tests require separately authorized equipment.

### P1.4 Make SQLite startup and auditing reliable

- Affected files include `database/connection.py`, `models.py`, `repository.py`, `memory.py`, `core/orchestrator.py` and formatters.
- Required changes resolve C07–C09. Serialize initialization, dispose replaced engines, perform atomic memory updates, adopt appropriate data paths and UTC handling, and preserve stable operation/attempt/approval identifiers. Surface persistence failure visibly with an explicit operational policy.
- Dependencies include P0.7 and approval event design from P0.3.
- Acceptance requires concurrent startup/migration without duplicate-column errors, correct counts, no leaked sessions and correct audit lineage across approval and retry. Existing user databases migrate without deletion.
- Relevant tests include concurrent clients against a temporary legacy SQLite file, idempotent migrations, rollback/resource release, disk-error mocks and redacted audit event assertions.

### P1.5 Simplify implementation at tested boundaries

- Affected files include `core/orchestrator.py`, `semantic/analyzers/base.py`, duplicate analyzer helpers and provider-resolution helpers.
- Required changes address D02. Extract small adapter/dispatch functions and reuse existing shared logic. Retire unused placeholder subsystems through a separate reviewed change. Avoid a general workflow engine.
- Dependencies include P0 and P1 behavioral fixes.
- Acceptance requires unchanged supported behavior and reduced duplication with no new disconnected abstraction.
- Relevant tests include orchestration, semantic, provider and confirmation regression suites, with unchanged public import compatibility.

## P2 — Packaging and distribution

### P2.1 Resolve source control and package identity

- Affected files include `.gitignore`, `src/synapsecli/**`, legacy tracked `app/**`, `main.py` and `pyproject.toml`.
- Required changes resolve G01 and P01. Preserve existing user changes, anchor the virtual-environment ignore and review the intended migration. Ask the owner to choose an eligible distribution name after checking PyPI again. Keep the import namespace and `synapse` command unless a compatibility reason requires otherwise.
- Dependencies are an owner decision on identity. Source inspection and a migration diff can be prepared before approval.
- Acceptance requires a clean checkout containing all required source and the intended metadata. The chosen install command must resolve to this project.
- Relevant tests include `git check-ignore`, a clean exported checkout build, normalized-name checks and external-directory entry-point smoke tests.

### P2.2 Complete metadata, license and dependency specification

- Affected files include `pyproject.toml`, `requirements.txt`, `requirements-dev.txt`, proposed README/LICENSE and `__init__.py`.
- Required changes resolve P02/P03. Select an owner-approved license, add long description/URLs and one version source. Consolidate dependency declarations and separate runtime/test/release tools. Preserve setuptools and explicit src discovery. Decide whether the provider SDK remains core or becomes an extra.
- Dependencies include P2.1 for final identity and owner licensing approval.
- Acceptance requires consistent version metadata, a complete package description and tested dependency ranges. Help and config must work under the documented minimal installation.
- Relevant tests include metadata validation, supported minimum/latest dependency resolution and version consistency.

### P2.3 Validate wheel, sdist and resource completeness

- Affected files include `pyproject.toml`, proposed `MANIFEST.in` if necessary, `resources/Dockerfile.sandbox`, test fixtures and CI artifact checks.
- Required changes resolve P04/P05. Include evaluation helpers/datasets consistently with shipped tests. Exclude user data, credentials, venvs and logs. Preserve embedded Python prompts and packaged Dockerfile. Stop tracking the real database in a later owner-reviewed change without deleting its local contents.
- Dependencies include P2.1/P2.2 and P0.7.
- Acceptance requires a wheel built from sdist to provide the same runtime modules/resources, artifact scans to pass and tests to work from the selected source artifact.
- Relevant tests include archive member assertions, secret-marker scans, resource access after installation and source-artifact test collection.

### P2.4 Prove installation independently of the checkout

- Affected files include packaging smoke tests and release workflow definitions.
- Required changes complete the installation test blocked during this audit. Install dependencies and wheel into a new isolated venv on an index-connected runner, remove source-path assistance and run from an unrelated empty directory. Test optional SDK/Docker absence if that configuration is supported.
- Dependencies include P2.3 and access to dependency indexes.
- Acceptance requires `synapse --help`, `synapse --version`, config and a safe mocked operation to succeed. Package writes must go to a temporary app-data location, never site-packages or the checkout.
- Relevant tests include subprocess tests of generated launchers on Windows, Linux and macOS and `pip check` in each test environment.

## P3 — Testing, benchmarking and CI

### P3.1 Preserve regressions and add safety gap coverage

- Affected files include `tests/test_command_safety_regressions.py`, `test_executor.py`, `test_confirmation_artifact.py`, parser/policy/provider/database tests and new focused regression modules as necessary.
- Required changes turn every confirmed S/C finding into a meaningful failing regression before its fix. Keep external boundaries mocked in the default suite. Add subprocess/network guards against accidental host side effects.
- Dependencies are the corresponding P0/P1 task definitions. Baseline is 331 passing tests in this audit.
- Acceptance requires explicit tests for the previously accepted semicolon sequence, ignored confirmation flag, denied executor policy, unsupported command classification and malformed JSON roots.
- Relevant tests are default offline pytest and a separately gated integration suite. Never substitute test-count growth for safety evidence.

### P3.2 Establish package and platform CI

- Affected files include proposed `.github/workflows/tests.yml`, packaging smoke tests, pytest configuration and development dependencies.
- Required changes add clean-checkout tests for supported Python versions on Windows, Linux and macOS, plus artifact builds, sdist reconstruction and installed-entry-point checks. Keep network-free regression jobs and separately enabled Docker/provider integration jobs.
- Dependencies include P2.1–P2.4 and P3.1.
- Acceptance requires all advertised matrix cells to pass or support claims to be narrowed. Build artifacts must be traceable to the tested commit.
- Relevant tests include minimum/latest dependencies, optional-feature absence, metadata validation and installed-wheel smoke tests.

### P3.3 Publish a reproducible benchmark protocol

- Affected files include `tests/evaluation/dataset.py`, datasets, harness, live runner, metrics and proposed benchmark documentation.
- Required changes implement the audit's benchmark definitions for accuracy, unsafe rejection, safe false rejection, safe execution success, P50/P95, call counts and OS support. Separate transport retries, model output and operation success. Redact all result artifacts and preserve dataset/model/version metadata.
- Dependencies include stable P0/P1 contracts and a held-out corpus. Live trials additionally require authorized provider access.
- Acceptance requires denominators, accepted-equivalence rules, skips, failures and environment details in every report. Offline expected-output stubs must never be reported as model command accuracy.
- Relevant tests include metric edge cases, small known-result datasets, guard failures and repeated controlled live runs without host mutation.

### P3.4 Complete dependency and artifact security checks

- Affected files include dependency specification, CI configuration and proposed release checks.
- Required changes run a maintained advisory scanner against installed/resolved runtime and development dependencies, and inspect wheel/sdist plus intended Git history for credentials and state. Triage reachability and available fixes without silently upgrading dependencies.
- Dependencies include P2.2/P2.3 and connected advisory/index access.
- Acceptance requires reviewed findings or documented release blockers, no synthetic secret markers in artifacts, and compatibility tests for approved upgrades.
- Relevant tests include scanner fixtures, redaction checks, dependency resolution and the full supported regression matrix after dependency changes.

## P4 — Documentation and public release

### P4.1 Align architecture, onboarding and safety claims

- Affected files include proposed README, `docs/architecture.md`, `High_Level_architectue.txt`, `docker.md`, `DATABASE_LAYER.md`, directory documentation, phase reports and `setup_shellpilot.sh`.
- Required changes resolve D01. Document actual execution modes, operation support, provider setup, data retention, Docker requirements, failure behavior and install commands. Clearly label historical experiments and estimates. Archive obsolete ShellPilot scaffolding through an explicitly reviewed change.
- Dependencies include P0–P2 supported behavior and the owner-approved name/license.
- Acceptance requires a new user to follow documentation without cloning for normal installation, without exposing credentials and without assuming all execution is sandboxed.
- Relevant tests include documentation command smoke tests in disposable environments and manual comparison of the documented flow to the current dispatcher.

### P4.2 Rehearse and approve a staged package release

- Affected files include proposed release workflow, changelog and release checklist.
- Required changes add a protected, manually approved trusted-publishing workflow. Upload already tested immutable artifacts to TestPyPI, verify their installation and metadata, then request explicit approval for PyPI publication. Keep build and publish permissions separate.
- Dependencies include all public-release acceptance criteria, P3 CI, identity eligibility, license and TestPyPI/PyPI account setup.
- Acceptance requires a successful recorded TestPyPI rehearsal, exact artifact provenance and explicit owner approval before production publishing.
- Relevant tests include downloaded-candidate installation, launcher/version checks, provider-free onboarding and safe supported-operation smoke tests. This plan authorizes no upload.

### P4.3 Prepare evidence-based portfolio material

- Affected files include README, architecture diagrams and proposed benchmark results documentation.
- Required changes distinguish shipped features, mocked tests, real platform integration and live model measurements. Describe the operation safety boundary accurately. Use no invented accuracy, latency, usage or production-deployment achievements.
- Dependencies include P3.3 and verified release status.
- Acceptance requires every resume claim to have a retained test, artifact or reproducible measurement. Prototype features are labeled as such.
- Relevant verification includes reviewing each claim against build logs, datasets and supported-platform results.

## P5 — Optional future improvements

### P5.1 Consider optimization after correctness

- Affected files include `llm/intent_prompt.py`, `shell_prompt.py`, `usage.py`, provider lifecycle and evaluation tooling.
- Required changes compare prompt size, call count and client reuse under held-out benchmarks. Evaluate a combined proposal call only as an experiment that retains independent deterministic authorization. Expand provider presets only with actual compatibility evidence.
- Dependencies include a stable release and P3.3 benchmarks.
- Acceptance requires measured latency/cost improvement with no regression in unsafe rejection, false rejection or valid-plan rate. Missing token usage stays unavailable rather than estimated.
- Relevant tests include offline contracts, repeated live held-out evaluations and provider timeout/rate-limit cases.

### P5.2 Expand the supported operation catalog selectively

- Affected files include operation definitions, platform adapters, schemas, policy and datasets.
- Required changes add only demonstrated user needs with deterministic argument/effect validation. Consider improving device features or opt-in memory only after privacy and platform requirements are satisfied. Avoid agent frameworks, extra databases and services.
- Dependencies include P0–P4 and a separate feature scope decision.
- Acceptance requires new operations to carry explicit support, approval, scope, retry and isolation rules with cross-platform behavior documented.
- Relevant tests include adversarial and safe operation fixtures, adapter integration and held-out benchmark additions.
