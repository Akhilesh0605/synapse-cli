# Synapse CLI technical audit and package readiness review

Audit date 29 December 2026. Scope is the current working tree at HEAD `9fd81c1`, including ignored `src/synapsecli/` files and uncommitted changes. Findings refer to current source line numbers, which may move during implementation.

## 1. Executive summary

**Hold public release.** This is a substantial working prototype with a real provider abstraction, two-stage generation, schemas, semantic analyzers, a capability policy matrix, confirmation resumption, persistence and evaluation tooling. The copied source passed **331 tests**. Those results establish regression coverage for the implemented contract. Additional mocked probes demonstrated that the contract permits commands and execution paths that violate the intended safety model.

The release blockers are deterministic authorization, validation of the complete command, approval of the exact execution artifact, secret handling, and a reproducible version-controlled package. The migration into `src/` is hidden by `.gitignore`. The desired distribution name `synapse-cli` is occupied by an unrelated project. Existing package metadata instead names `synapsecli`.

Preserve the implementation and simplify its boundaries. Retain the provider interface, schemas, SQLite, CLI and reusable tests. Replace command-string authorization with a small catalog of explicitly supported operations, typed arguments and platform adapters. Treat generated intent and risk labels as untrusted suggestions. Reject unsupported operations before execution. A second model call does not create an authorization boundary.

Only this document and `IMPLEMENTATION_PLAN.md` are audit deliverables. Application files, configuration, user databases, secrets and Git state were preserved. Builds, probes, installs and tests used an external temporary copy. No live LLM request or potentially harmful host operation was made.

## 2. Current project status

The working tree contains deleted legacy `app/` modules, modified tests and metadata, a modified tracked SQLite database, and ignored new source. `git check-ignore src/synapsecli/__init__.py` returns the source path. The existing `synapsecli/` directory is a virtual environment, while `src/synapsecli/` is the import package. The broad ignore pattern matches both. A fresh checkout would therefore lack the audited implementation until the owner resolves and records the migration.

There is a modern `pyproject.toml`, a `synapse` console entry point, package Docker resources and user data directory logic already implemented. README, license and CI workflows are absent. `docs/architecture.md` is empty. Other architecture documents describe older `app/` paths or universal Docker execution. The actual pipeline selects host execution for many capabilities.

## 3. Existing architecture and execution flow

```mermaid
flowchart TD
  A[console script or main.py] --> B[CLI loads dotenv and initializes database]
  B --> C[process_query reads behavioral memory]
  C --> D[LLM intent call and IntentSchema]
  D --> E[Intent PolicyEngine]
  E --> F[AI answer, browser navigation, Windows device action]
  E --> G[LLM shell synthesis and ShellCommandSchema]
  G --> H[Regex command validator]
  H --> I[Lightweight parser and capability analyzer]
  I --> J[ExecutionPolicyEngine]
  J --> K[Return pending artifact if confirmation required]
  K --> L[CLI approval and execute_confirmed]
  L --> H
  J --> M[Username and executable rewriting]
  M --> N[Host shell or Docker executor]
  N --> O[Classify failure]
  O -->|repair eligible, maximum two repairs| G
  N --> P[Result, SQLite history, behavioral memory]
```

`core/orchestrator.py:608` performs memory injection, intent generation and policy evaluation. AI, browser and device actions branch before shell validation. Shell requests pass through `_validate_and_execute` at line 321. Confirmation occurs at lines 441–462, followed by command mutation at lines 464–513 and execution at lines 515–519. Retry generation uses the same static, semantic and execution-policy checks. The local retry counter is bounded to two repairs, but approval state survives changed commands and partial effects are not assessed.

`execute_confirmed` at line 856 reconstructs the supplied artifact and revalidates shell commands. It does not regenerate the approved command before the first resumed execution. It also does not authenticate, expire or consume the artifact. In the current in-process CLI that is chiefly an API design concern. It would become a stronger security boundary if exposed remotely or loaded from untrusted storage.

The database stores query, command, output and structured traces. Successful shell commands can become later LLM memory context. The provider factory caches clients by effective configuration. The CLI formats results using Rich and opens returned navigation URLs.

## 4. Component implementation status

| Component | Classification | Evidence and qualification |
|---|---|---|
| Package skeleton and console entry | Partially implemented | `pyproject.toml:1` supplies setuptools, src discovery and `synapse`. No version option, release documentation or committed migration. |
| CLI interaction | Partially implemented | `cli/main.py:88` supports run, config, debug and confirmation. Most pipeline failures still return process success. |
| Provider abstraction and factory | Fully implemented for its local interface | `llm/providers/base.py:16`, `provider_factory.py:128`. Mocked provider/lifecycle tests pass. Live compatibility with every preset is unverified. |
| Intent extraction and shell generation | Partially implemented | Real provider calls and schema parsing exist. Non-object responses can crash. |
| Schemas | Partially implemented | Constraints exist, but model flags and risk are not consistently enforced downstream. |
| Risk and execution policies | Partially implemented | Deterministic matrix and checks exist, but inputs include model-selected risk and broad capability inference. |
| Command parsing and semantic validation | Partially implemented | Domain classification works for covered cases. Complete shell syntax and argument effects are not validated. |
| Host execution protection | Broken as a security boundary | Explicit shells interpret arbitrary command strings. Permission flags are keyword checks. Denied policy probe still spawned a mocked subprocess. |
| Confirmation artifact | Partially implemented | Reuse and revalidation exist. Later mutation and retry approval reuse break exact-artifact approval. |
| Retry mechanism | Partially implemented | Bounded repair loop and failure classifier exist. No side-effect/idempotency contract. |
| Docker sandbox | Partially implemented | Read-only root/workspace, no network, CPU/memory limits and non-root user exist. Cleanup and platform semantics remain incomplete. Daemon access unavailable. |
| SQLite history | Partially implemented | Lazy engine, transactional sessions, additive migration and queries exist. Retention, redaction and startup concurrency need work. |
| Behavioral memory | Partially implemented | Top-five command reuse exists. Remote disclosure, races and opt-out need addressing. |
| Formatting and tracing | Partially implemented | Stage timings and result views exist. Raw strings are rendered and errors are inconsistently surfaced. |
| Evaluation tooling | Fully implemented for mocked evaluation | Dataset loader, metrics, offline runner and guarded provider harness exist. This does not measure real command accuracy. |
| Input sanitizer, universal sandbox and scalar risk score described in old docs | Missing from current execution flow | Documentation describes earlier plans rather than active code. |
| `intent_engine/`, `shell_engine/`, `logger/`, root `prompts/` | Unused placeholders | `.gitkeep` files. Actual prompts live in Python modules and logging uses standard loggers. |
| PyPI release workflow, README, license, CI | Missing | No corresponding tracked release files or workflows were found. |

## 5. File-by-file technical findings

Evidence labels distinguish **confirmed** implementation defects and mocked reproductions, **risk** requiring further environmental verification, and **proposal** improving a design without claiming an observed failure. Release blocking applies to the intended public shell-execution product.

| ID | Evidence and severity | Existing behavior and root cause | Expected behavior and recommended fix | Impact and release block |
|---|---|---|---|---|
| G01 | Confirmed, High. `.gitignore:73` pattern `synapsecli/` and `src/synapsecli/__init__.py:1` | The package source is ignored while tracked legacy modules are deleted. An unanchored directory pattern also matches nested source. | Anchor the virtual-environment exclusion and explicitly review/stage the src migration in a later authorized change. Verify a clean checkout builds. | Entire installed product and CI. **Yes**. |
| S01 | Confirmed, Critical. `execution/executor.py:23`, `:45`, `:69` | Boolean network/write/spawn restrictions inspect only the first whitespace token, then execute the complete string through PowerShell, CMD or Bash. `shell=False` still launches a shell interpreter. | Authorize typed operations and exact argument sets, execute argv without an interpreter where possible, and isolate approved shell-only operations. | Every host execution path. **Yes**. |
| S02 | Confirmed, Critical. `schemas/command_schema.py:41`, `validator/command_validator.py:223`, `semantic/semantic_validator.py:60` | PowerShell semicolons are allowed and semantic checks analyze the primary command. A harmless two-command sequence passed all gates and reached the mocked host executor. Pipelines are preserved by the parser but their stages are not validated by the semantic validator. | Reject unsupported grammar, or parse and authorize every stage, expression, redirection and argument effect. Add composed-command regressions. | Static validation, parser, analyzers and execution. **Yes**. |
| S03 | Confirmed, High. `core/orchestrator.py:405`, `:441`, `execution/execution_policy.py:226` | Execution confirmation derives from policies and model risk, while `ShellCommandSchema.requires_confirmation` is ignored. A LOW command with this flag true executed in the mock. | The strictest requirement must win. Establish deterministic minimum risk and approval per operation, including argument effects. | Intent/command schemas, UI and policies. **Yes**. |
| S04 | Confirmed, High. `core/orchestrator.py:464` | Username/executable substitution occurs after validation and approval. `$USER` replacement runs before `$USERNAME`, producing a username suffixed with `NAME` in a harmless output probe. | Resolve inputs and executable paths before validating an immutable artifact. Never use substring replacement for shell variables. | Cross-platform paths, trace fidelity and confirmation. **Yes**. |
| S05 | Confirmed, High. `core/orchestrator.py:534`, `:562`, `:894` | Generated repairs re-enter validation but retain `confirmation_satisfied=True`. Retry eligibility is based on stderr phrases, including permission errors, without assessing completed side effects. | A changed artifact needs its own authorization. Restrict automatic re-execution to operations with a proven safe retry contract. Keep the local counter authoritative. | Recovery, approval and mutation semantics. **Yes**. |
| S06 | Confirmed, High. `execution/executor.py:55`, `sandbox.py:115` | Executors assume upstream authorization. Direct execution with an `allowed=False` policy still called the mocked subprocess and returned success. Host execution also ignores dry-run and sandbox-required flags. | Enforce denied, dry-run, approved-artifact and executor-selection invariants at dispatch and executor boundaries. | Embedding API and future callers. **Yes**. |
| S07 | Confirmed, High. `semantic/analyzers/runtime_analyzer.py:177`, `:194`, `semantic_validator.py:83` | Arbitrary Python/Node invocations are runtime information. Unsupported package operations return confidence 0.6 and `supported=False`, yet semantic validation accepts matching capability above 0.5. | Require explicit support and validate allowed subcommands, flags, operands and interpreted code independently. | Runtime commands and capability policy. **Yes**. |
| S08 | Confirmed, High. `semantic/analyzers/vcs_analyzer.py:9`, `network_analyzer.py:75`, `application_analyzer.py:124` | Command family/name drives classification. Mutating Git branch/remote variants, curl file output, network adapter changes and arbitrary launch targets can inherit broad permissions. | Derive effects from the complete supported operation and platform. Treat unknown flags and launch targets as unsupported. | All domain analyzers, especially writes disguised as reads. **Yes**. |
| S09 | Confirmed, High. `risk/policy_engine.py:114`, `:290`, `validator/command_validator.py:86` | Protected paths rely on string patterns instead of resolution. A `PROTECTED_PATH_TARGET` critical violation is absent from `block_rules` and becomes confirmation rather than the documented hard block. | Canonicalize operands using the target platform, enforce workspace boundaries and symlink policy, and correct hard-block decision membership. | Intent policy, command policy and platform adapters. **Yes**. |
| S10 | Confirmed, High. `execution/executor.py:69`, `schemas/execution_policy_schema.py:65` | Host execution inherits environment and cwd. Output is captured without enforcing declared byte caps, and only the immediate process is controlled by subprocess timeout. | Use explicit cwd and a minimal environment, bounded output collection and process-tree cancellation on each supported OS. | Secret exposure, memory consumption and lingering child processes. **Yes**. |
| S11 | Confirmed, High. `execution/sandbox.py:134`, `:193` | Timed-out Docker clients are not followed by container termination. Containers have no recorded name/id for cleanup, PID limit, capability drop or no-new-privileges setting. | Track container identity and clean it in finally. Add PID/process restrictions and privilege hardening. Test forced timeout with a real daemon. | Sandbox availability and host resource protection. **Yes**. |
| S12 | Confirmed design gap, High. `execution/sandbox.py:33`, `:106`, `resources/Dockerfile.sandbox:1` | Entire cwd is mounted readable, including possible secrets. CMD is run as Bash, and Linux PowerShell cannot reproduce Windows host APIs. Network/write flags from policy do not alter the fixed container configuration. | Limit copied inputs or mount scope, define supported sandbox platforms, reject incompatible shells and make capability support explicit. | Windows behavior, secret confidentiality and useful isolation. **Yes** for advertised cross-platform execution. |
| S13 | Confirmed, High. `database/repository.py:68`, `database/memory.py:81`, `core/orchestrator.py:612` | Full commands, queries and outputs persist without redaction. Top commands return to the remote intent provider as memory. No retention/consent control exists. | Redact before every sink, default to minimal records, make memory opt-in and provide retention/deletion controls. | Database, prompts, logs and provider requests. **Yes**. |
| S14 | Confirmed design gap, Medium. `cli/main.py:27`, `llm/llm_config.py:243`, `cli/main.py:179` | Importing CLI discovers local dotenv configuration. Base URLs can be arbitrary and are displayed as text. There is no explicit trusted configuration boundary or URL credential redaction. | Define configuration scope, validate provider URL schemes, redact userinfo/query credentials and require deliberate use of untrusted cwd configuration. | Credential routing and onboarding. **Yes** for default execution from untrusted directories. |
| S15 | Risk, Medium. `core/orchestrator.py:285`, `cli/main.py:112` | LLM-provided navigation URLs pass directly to the OS browser handler without a scheme allowlist. | Restrict supported schemes and percent-encode search terms. Require approval for local files or external protocol handlers. | Browser/device branch bypasses shell validation. **Yes** until the supported boundary is explicit. |
| C01 | Confirmed, High. `llm/client.py:96`, `llm/shell_generator.py:93`, `utils/json_utils.py:29` | `[]` and `null` produce TypeError/AttributeError rather than a controlled refusal. Parsers assume a JSON object. Non-string field normalization also occurs outside complete shape validation. | Validate response presence, type, size and root object before access. Return typed generation failures consistently. | CLI reliability and retry generation. **Yes**. |
| C02 | Confirmed static gap, Medium. `llm/providers/openai_compatible.py:175`, `:182` | Only the SDK call is inside the exception handler. Empty choices or null content can fail outside provider error translation. SDK retry defaults and an output budget are not configured explicitly. | Validate response envelopes, handle refusal/empty output, set bounded request/output/retry budgets, and classify 429/timeouts explicitly. | All compatible providers and latency guarantees. **Yes** for reliable error handling. |
| C03 | Confirmed, Medium. `llm/client.py:98`, `llm/shell_generator.py:96`, `formatter/error_formatter.py:115` | Raw model content and schema errors reach logs; commands/results are interpolated as Rich markup. Terminal-control/redaction policy is absent. | Use redacted structured diagnostics and render untrusted text literally with terminal-control filtering. | Debugging, confirmation display and privacy. **Yes** for safe approval display. |
| C04 | Confirmed, Medium. `cli/main.py:118`, `:40`, `src/synapsecli/__init__.py:11` | `--version` is treated as a run option and fails. Error/blocked/execution_failed responses are formatted without a nonzero CLI exit. | Implement version from one source and stable nonzero exit statuses for failures and cancellations as documented. | Automation and desired install experience. **Yes**. |
| C05 | Confirmed, Medium. `utils/windows_volume.py:26`, `:30`, `core/orchestrator.py:699` | Set/adjust volume uses the down-key path, percentages mean keypress counts, and mute toggles rather than setting mute. Numeric bounds are absent. | Provide real bounded device semantics or explicitly narrow/remove these operations. Keep handlers mocked until Windows hardware checks are authorized. | Device control and feature claims. **Yes** if retained as supported. |
| C06 | Confirmed, Medium. `utils/windows_brightness.py:23`, `core/orchestrator.py:171`, `:214` | Zero is converted to one and negative levels are converted to positive. Device subprocess exceptions can escape normal result handling. | Typed bounded parameters, correct zero semantics and consistent device error results. | Device actions and CLI recovery. **Yes** if retained. |
| C07 | Risk, Medium. `database/connection.py:64`, `:96`, `:120`, `database/memory.py:25` | Global lazy engine initialization and additive migration are unsynchronized. Reconfiguration replaces engines without disposal. Memory increments use read-modify-write. | Serialize initialization, dispose replaced engines and use atomic upsert/updates. Test simultaneous CLI startup and migration on a temporary legacy database. | Startup, lost counters and SQLite lock failures. **Yes** for reliable concurrent use. |
| C08 | Confirmed, Low. `database/connection.py:32`, `database/models.py:33`, `schemas/execution_schema.py:7` | macOS uses the Linux data convention. UTC timestamps are naive and Pydantic class configuration is deprecated. | Use documented platform paths and UTC timestamps. Migrate schema configuration within the declared supported Pydantic range. | User expectations and future compatibility. **No**, with documented limits. |
| C09 | Confirmed design gap, Medium. `core/orchestrator.py:780`, `database/repository.py:129` | A pending artifact and resumed result get separate request identities. Audit stores confirmation-required rather than an explicit approved event. Persistence errors are surfaced in a field that normal formatting does not show. | Stable operation ID with attempt/approval events, visible audit failures and an explicit fail-open/fail-closed persistence policy. | Accountability and troubleshooting. **Yes** for security audit claims. |
| C10 | Risk, Low. `llm/provider_factory.py:159`, `:174`, `providers/openai_compatible.py:92` | Cache eviction/reset drops references without closing clients. Explicit cleanup exists but CLI shutdown does not call it. Closing a provider can race a user of its client. | Close on controlled shutdown and define ownership for embedding. Avoid creating a new lifecycle abstraction unless needed. | Long-lived embedding and connection resources. **No** for short CLI use. |
| C11 | Confirmed, Medium. `core/orchestrator.py:489` | Launch-resolution raw regex strings contain doubled `\\s` escapes, matching a literal backslash rather than ordinary whitespace. A typical `start notepad` does not match. | Remove the post-approval rewrite path through S04 and resolve supported launch arguments structurally before authorization. | Application launch resolution and missing-executable recovery. **No** if generic app launching is excluded from the first release. |
| C12 | Confirmed static gap, Medium. `core/orchestrator.py:350`, `semantic/semantic_validator.py:60`, `execution/executor.py:47` | Intent shell/OS policy is checked before synthesis, but the synthesized command's shell is not compared back to the authorized platform/intent at dispatch. | Bind the approved operation to the actual shell/platform and verify available executables. Reject incompatible adapters before spawning. | Cross-platform correctness and authorization consistency. **Yes** for advertised multi-platform behavior. |
| P01 | Confirmed external conflict, High. `pyproject.toml:6` | Requested `synapse-cli` already names another PyPI project. Metadata instead declares `synapsecli`, which is a distinct normalized name. | Keep names unchanged during audit. Owner chooses an eligible distribution and documents its import/command names. | Installation promise and publication. **Yes**. |
| P02 | Confirmed, High. `pyproject.toml:4`, `:7`, absent root README/license/workflows | Metadata lacks long description, license and project URLs. No automated clean-checkout release path exists. | Add owner-approved license and README, fill metadata, and gate builds/releases with CI. | Distribution provenance, licensing and usability. **Yes**. |
| P03 | Confirmed, Medium. `pyproject.toml:23`, `requirements.txt:1`, `requirements-dev.txt:1` | Most dependency ranges are unconstrained, requirements duplicate metadata, and development requirements omit build/backend installation. The existing venv lacks setuptools. Python 3.10–3.13 support is declared but only 3.13 was exercised. | Establish one runtime dependency source, separate test/build tools and test minimum/latest compatible versions across the claimed matrix. | Reproducibility and compatibility. **Yes** until matrix passes. |
| P04 | Confirmed artifact gap, Medium. `pyproject.toml:36`, `tests/conftest.py:10`, `tests/evaluation/dataset.py:1` | Rebuilt wheel contains source and Dockerfile correctly. Rebuilt sdist omits evaluation helper files and dataset files required by shipped evaluation tests. | Include test support/data in sdist or exclude unusable tests deliberately. Rebuild wheel from sdist and run its tests. | Source consumers and release reproducibility. **Yes** for source-release acceptance. |
| P05 | Confirmed, High. tracked `synapsecli.db`, `.gitignore:91` onward | Working database remains tracked and is modified. New database files are not generally ignored. Credential file contents were deliberately not inspected. | Stop tracking sample/user state in a later approved migration, use synthetic fixtures and scan candidate artifacts/history without printing secrets. Do not delete the user's database. | Privacy and package/repository hygiene. **Yes** for public repository release. |
| D01 | Confirmed, Medium. `docs/architecture.md` empty, `docs/High_Level_architectue.txt:31`, `docs/docker.md:1`, `setup_shellpilot.sh:1` | Docs imply universal isolation. Setup script scaffolds a different ShellPilot tree. Root test scripts do not represent the current normalized CLI. | Replace stale claims and archive obsolete scaffolding explicitly. Document actual supported operations and unsafe/unsupported cases. | Onboarding and portfolio credibility. **Yes** for safety claims. |
| D02 | Proposal, Low. `semantic/analyzers/base.py:34`, repeated analyzer helpers, `core/orchestrator.py:169` | Verb splitting and provider resolution helpers are repeated. Orchestrator mixes devices, browsers, validation, retries and persistence in 913 lines. Empty subsystem directories imply inactive architecture. | Consolidate only shared behavior and split orchestration at existing boundaries after safety fixes. Remove unsupported features from the release scope. | Maintenance and review effort. **No**. |

Paths in this table under `core/`, `llm/`, `execution/`, `schemas/`, `semantic/`, `risk/`, `database/`, `formatter/`, `utils/`, and `cli/` are relative to `src/synapsecli/`. Root and docs paths are written explicitly. G01's ignore pattern is located by text, with its exact current line recorded in the inventory below.

## 6. Security boundaries and recommended enforcement

Actual boundaries are Pydantic shape checks, pattern checks, capability inference, a user confirmation prompt, and the selected OS process/container boundary. Only Docker execution supplies filesystem/network isolation. Normal and restricted host modes run with the user's process privileges. Restricted mode is a policy label plus a few command-name checks. Confirmation authorizes an artifact but presently permits later rewriting and approval reuse on repaired commands.

The sandbox fails closed when Docker or the image build is unavailable. No host fallback was found. Existing restrictions are valuable, but mounting the full cwd read-only still permits reading secrets and returning them in captured output. No Docker socket or host network mount was found. Container runtime security remains dependent on the host daemon, image contents and runtime settings.

Practical target boundaries are an untrusted proposal, a normalized typed operation, deterministic effect and path validation, explicit approval bound to that immutable operation, then controlled dispatch. Start with a small read-only catalog. For each write operation, define required approval, exact target scope, environment, timeout and whether isolation is supported. Use the actual operation to set minimum risk. A model can request stricter treatment but cannot lower it. Reject unknown grammar and options. Full arbitrary-shell support should remain outside the initial safety promise.

Resolve paths and executables before approval. For operations that require a shell, display the final command and environment scope, validate supported syntax, and execute in a compatible sandbox. Revalidate and reapprove any changed retry artifact. Bind approval to content, cwd, execution mode and affected paths. Within a local process an immutable object suffices. External persistence would require expiry, integrity and replay controls.

Use a minimal child environment, redaction before persistence and provider context, bounded output and process-tree/container cleanup. No keyword list can guarantee these boundaries. Keep system prompts as task guidance. Browser and device adapters must use the same deterministic authorization dispatcher.

## 7. Runtime and test results

The audit used a temporary workspace outside the repository. Source, tests and relevant metadata were copied there, excluding bytecode and egg-info. The root `.env`, existing database, logs and development artifacts were excluded. Provider credentials were removed from child environments, dotenv loading disabled, test plugin autoload disabled and the database redirected into temporary storage. `PYTHONDONTWRITEBYTECODE=1` prevented source-tree bytecode changes. The suite used the existing project virtual environment against the copied source. A separate fresh venv tested installation, with the limitations below.

| Actual operation | Observed result | Interpretation |
|---|---|---|
| Parse all 67 package Python files with `ast.parse` | Pass | No syntax error in the audited source. This does not prove runtime reachability on other OS versions. |
| `<project-venv-python> -m pytest -q -p no:cacheprovider -m "not live"` in the copied repository | **331 passed**, 23 warnings, 9.27 seconds | Tests include mocked providers, schema failures, parser/analyzer behavior, confirmation, policy, executor, SQLite migration and evaluation guards. Suite wall time is not a product benchmark. |
| Direct executor smoke with `Write-Output synapse-audit-marker` in an external temporary cwd and credential-sanitized environment | Success, exit 0, expected marker only | Verifies a real harmless PowerShell execution. No filesystem/device mutation was requested. |
| `<project-venv-python> -m pip check` | Exit 0, no broken requirements | Installed environment consistency, without a vulnerability claim. |
| `<project-venv-python> main.py --help` | Exit 0 | Displays run/config and completion options without provider credentials. |
| `<project-venv-python> main.py --version` | Exit 2 | Reports no such option. Release requirement fails. |
| `<project-venv-python> main.py config` with sanitized environment | Exit 0 | Shows the Groq preset/default model and missing-key status without printing credentials. No provider connection was made. |
| Harmless `Write-Output` semicolon probe, executor mocked | Reported success and passed the whole string to the executor | Confirms S02 without executing a compound command. |
| LOW command with `requires_confirmation=True`, executor mocked | Reported success without confirmation | Confirms S03. |
| `pip frobnicate` semantic probe, no execution | `safe=True`, confidence 0.6, `supported=False` | Confirms S07. |
| `Write-Output $USERNAME`, executor mocked | The captured text ended with the substituted username plus `NAME` | Confirms S04. The account value is omitted here. |
| Denied policy passed directly to CommandExecutor, subprocess mocked | `success=True`, subprocess called once | Confirms S06. |
| Intent/shell generation with fake `[]` and `null` responses | Intent TypeError, shell AttributeError | Confirms C01. Invalid object fields instead return None through the current schema error path. |
| Mocked repaired-command approval probe | The first LOW command failed, then a different MEDIUM command with confirmation required executed and returned success | Confirms approval inheritance on changed repairs. Source confirms maximum two repairs and validation on each iteration. No live mutation/retry was attempted. |
| `python -m venv <audit-temp>/clean` | Pass | Creates a fresh isolated environment outside the repository. |
| `<clean-python> -m pip install --retries 0 --timeout 8 "setuptools>=68" wheel` | Exit 1, no matching distributions available through the configured environment | Build-tool installation blocked in this execution environment. Does not establish absence of these packages on public PyPI. |
| `<project-venv-python> -m build --no-isolation --outdir <audit-temp>/artifacts` | Exit 1, `setuptools.build_meta` unavailable | Existing venv lacks setuptools. The declared isolated build should acquire it when an index is reachable. |
| `setuptools.build_meta.build_wheel()` and `build_sdist()` using available system setuptools in the temporary source copy | Both succeed | Produces new artifacts from current source independently of unreadable pre-existing dist files. This is a controlled backend build, not a fully isolated frontend build. |
| Rebuilt wheel inspection | 73 members, including 67 Python files and `synapsecli/resources/Dockerfile.sandbox` | No `.env`, `.db` or `.pyc` members. Prompts are shipped as Python source modules. |
| Rebuilt sdist inspection | 117 members, no `tests/evaluation/` files and no `pytest.ini` | Shipped test modules have missing evaluation support. No `.env`, `.db` or `.pyc` members were found. |
| `<clean-python> -m pip install --no-deps --no-index <rebuilt-wheel>` | Exit 0 | Wheel installation and console launcher generation work without cloning the repository. Dependencies were intentionally omitted for this probe. |
| `<clean>/Scripts/synapse.exe --help` after no-deps install | Fails with missing typer | Expected missing dependency result, not proof of an undeclared dependency. |
| `<clean-python> -m pip install --retries 0 --timeout 8 <rebuilt-wheel>` | Exit 1, typer unavailable from configured package index | Fully clean dependency-resolved installation remains blocked. |
| Installed-wheel help from an external cwd, with existing dependency site-packages explicitly supplied to the clean interpreter | Exit 0, import resolves to clean venv site-packages | Confirms wheel runtime package layout and repository independence with reused dependencies. This is not a clean dependency resolution test. |
| `docker version --format "{{.Server.Version}}"` | Exit 1, Docker config and daemon pipe access denied | Docker CLI exists. Daemon readiness and container execution cannot be verified. No build or container was launched. |

Tests were reviewed for subprocess/provider boundaries before execution. Root `test_main.py` was not run because it writes a results file and exercises outdated invocation patterns. `test_commands.py` and `temp.py` are manual analyzer probes, not required regression entry points. Existing dataset metrics and historical phase reports were inspected but their claimed live numbers were not adopted as this audit's measurements.

## 8. Packaging and PyPI readiness

### Naming and install experience

On 29 December 2026 a direct PyPI JSON API request returned HTTP 200 for `synapse-cli`, version 0.1.3, described as an MCP Server Generator CLI. It returned HTTP 404 for `synapsecli`. The web text reader could not retrieve these JSON pages, so the connected Playwright request client performed the lookup. A 404 does not reserve a name or guarantee that publication will be accepted. [Existing distribution metadata](https://pypi.org/pypi/synapse-cli/json) · [Current configured-name lookup](https://pypi.org/pypi/synapsecli/json)

`synapse-cli` and `synapsecli` remain distinct under the package-name normalization rules. The simplest candidate is the currently configured `synapsecli`, subject to owner approval and a fresh availability check. More distinctive alternatives include `synapse-shell-assistant` and an owner-qualified name. Those alternatives were not checked or reserved. The import namespace can remain `synapsecli`, and the console command can remain `synapse`, subject to documenting possible command-name collisions.

### Packaging decisions

Retain setuptools and the existing src layout. Package discovery and resource inclusion worked in the fresh build. Complete metadata rather than swapping build systems. Add README, selected license text/expression, project URLs and a consistent version source. The current build minimum is adequate for the current file, while introducing newer license metadata requires selecting a backend version that supports it. [Setuptools discovery documentation](https://setuptools.pypa.io/en/latest/userguide/package_discovery.html) · [Python packaging tutorial](https://packaging.python.org/en/latest/tutorials/packaging-projects/)

The console entry is already `[project.scripts] synapse = "synapsecli.cli.main:main"`. A supported installation must let help/version/config run from an unrelated cwd with no provider credentials, Docker, source checkout or repository writes. Configuration errors should be actionable and fail before command execution.

Runtime dependencies should describe tested compatible ranges for Typer, Rich, Pydantic and SQLAlchemy. Keep pytest, build and upload/check tools in development/release dependencies. The OpenAI-compatible SDK is currently mandatory in metadata despite lazy loading. For simple onboarding, retaining one transport SDK is reasonable initially. An optional provider extra is also viable if help/config and error messages are tested without it. External provider credentials or an explicitly configured local endpoint are required only for inference, not installation or help. Docker is an optional external runtime prerequisite for isolated execution. Missing Docker must continue to block sandbox-required operations without fallback.

Use explicit platform data locations, lazy initialization and no installation-time writes. The existing DB environment override and per-user Windows location are useful foundations. Provide memory/retention controls before enabling history reuse by default. Prompts already live inside the package. Access package resources through a stable package-resource mechanism if support later extends beyond ordinary unpacked wheels.

### Release flow proposal

Build wheel and sdist from a clean checkout, then build a wheel from that sdist. Inspect members and metadata, run distribution metadata checks, and install each candidate into a fresh environment. Test from an external cwd without PYTHONPATH. Include tests and their fixtures together in sdist, or explicitly define an artifact-only test suite. Exclude user data, secrets, venvs, logs and build outputs.

Use GitHub Actions to test supported Python/OS combinations and build once. A separate approved publishing job should upload those exact artifacts to TestPyPI and later PyPI using trusted publishing and a protected release environment. TestPyPI validation must account for dependencies that may not be hosted there, using a reviewed dependency installation procedure rather than treating any extra index as interchangeable. No publishing credentials or workflow was created during this audit. [Packaging release workflow guidance](https://packaging.python.org/en/latest/guides/publishing-package-distribution-releases-using-github-actions-ci-cd-workflows/)

## 9. Dependency and compatibility assessment

The tested project environment contained Typer 0.25.1, Rich 15.0.0, Pydantic 2.13.4, SQLAlchemy 2.0.50, OpenAI SDK 2.41.0, python-dotenv 1.2.2, pytest 9.0.3 and build 1.6.1.

Current metadata declares Python >=3.10 and classifiers through 3.13. Syntax parsing and the observed runtime are compatible with the tested Python 3.13 interpreter. Compatibility on 3.10, 3.11, 3.12, Linux and macOS remains unverified. Test actual shell availability rather than inferring it solely from OS name. `powershell` is assumed on Windows, `bash` elsewhere, and CMD has no native implementation inside the Linux sandbox.

The dependency list was inspected before installation attempts. Runtime metadata contains typer, rich, pydantic>=2, sqlalchemy, openai>=1.0 and python-dotenv. `requirements.txt` duplicates these with weaker constraints. `requirements-dev.txt` only supplies pytest. Deprecation warnings show use of naive `datetime.utcnow` and class-based Pydantic configuration. No installed-environment dependency conflict was found by pip check. This audit did not complete an advisory database scan and makes no vulnerability-free dependency claim.

Use a coherent supported dependency range and a reproducible development environment while keeping library runtime requirements appropriately flexible. Test lowest and latest supported dependencies. Explicitly cap unsupported major versions where the current code relies on APIs scheduled for removal. Keep provider presets as configuration conveniences rather than claims that all endpoints accept identical temperature, seed, response format and model options.

## 10. Recommended architecture and repository structure

Preserve the two-stage model interaction until measured evidence justifies changing it. Its purpose is structured proposal generation. Independent deterministic authorization must cover every branch. Keep the registry only to the extent that it supports a reviewed operation catalog. Avoid expanding a partial shell parser into an implicit general security parser.

```mermaid
flowchart LR
  CLI[CLI input] --> CFG[Explicit configuration]
  CFG --> LLM[Provider proposal]
  LLM --> PLAN[Typed supported operation]
  PLAN --> CHECK[Effects, arguments, paths and platform checks]
  CHECK --> APPROVE[Immutable artifact approval]
  APPROVE --> DISPATCH[Authorized dispatcher]
  DISPATCH --> HOST[Constrained host adapter]
  DISPATCH --> BOX[Compatible Docker adapter]
  HOST --> AUDIT[Redacted result and audit events]
  BOX --> AUDIT
```

Proposed structure keeps existing modules where practical.

```text
pyproject.toml
README.md
LICENSE
src/synapsecli/
  __init__.py
  cli/main.py
  core/orchestrator.py
  schemas/                 # proposals, immutable operation and result
  llm/                     # configuration, provider, prompts and usage
  risk/policy_engine.py    # deterministic operation authorization
  validator/               # supported grammar and operand checks
  semantic/                # catalog-backed classification helpers
  execution/               # dispatcher, host adapter, Docker and cleanup
  database/                # lazy SQLite, migration and redaction boundary
  formatter/               # literal rendering and diagnostics
  resources/Dockerfile.sandbox
tests/
  evaluation/              # cases, scoring, fake provider and guarded live runner
.github/workflows/         # tests, package build, gated publishing
docs/                      # supported operations, threat model and decisions
```

Do not introduce agent frameworks, microservices or another database. Consolidate duplicate PowerShell verb parsing and duplicated provider-resolution helpers only after preserving tested behavior. A thin CLI should dispatch, prompt and format. The orchestrator should coordinate proposal, validation, approval and execution. Device and browser actions should be adapters, not special authorization paths.

Backward compatibility should retain the `synapsecli` import namespace, current query shorthand, `run`, `config`, environment variable precedence and legacy database migration. Add version/error exits deliberately. Preserve old data while migrating schema and privacy defaults. Stricter rejection of previously accepted unsafe shell forms is an intentional security behavior change that requires release notes. Model-specific options should be configurable without changing the public operation contract.

## 11. Prioritized implementation roadmap

1. P0 closes S01–S15 through a supported operation boundary, exact approval, isolation, cleanup and privacy controls. Add regression cases that currently demonstrate gaps.
2. P1 makes generation failures, CLI exits, device/platform behavior, persistence and configuration predictable.
3. P2 completes the src migration, chooses a distribution identity and verifies clean wheel/sdist installation.
4. P3 adds cross-platform artifact CI, adversarial safety tests and reproducible benchmarks.
5. P4 aligns documentation and resume claims with observed behavior and runs an approved staged release.
6. P5 considers provider optional extras, prompt optimization and narrowly scoped additions only after release gates pass.

`IMPLEMENTATION_PLAN.md` defines affected files, dependencies, acceptance criteria and tests for each work item.

## 12. Release acceptance criteria

- Every supported operation has deterministic effects and scope, independent of model labels. Unknown commands, syntax and options fail closed. Unsupported interpreter payloads never reach host execution.
- Every denied, dry-run and sandbox-required decision is enforced by the actual dispatcher/executor. All side-effect adapters share approval semantics.
- Approval identifies the immutable final artifact. Changes to command, targets, cwd or execution mode invalidate approval. Changed repairs receive fresh approval, and retry budgets are locally enforced.
- Host and Docker execution terminate descendants/containers on timeout, bound output, restrict environment and have supported-platform tests. Missing Docker cannot fall back to the host.
- Secret redaction, safe terminal rendering, history retention and memory consent are tested using synthetic markers. No real secret or database is included in Git or artifacts.
- All regression and new adversarial cases pass across the advertised OS/Python matrix. Unrun cases are visible. A passing mocked benchmark is never described as real LLM accuracy or physical isolation proof.
- A clean checkout builds both artifacts. A fresh environment installs dependencies, invokes `synapse --help`, `synapse --version` and config outside the repository, and can complete a safe mocked/isolated request.
- Source distribution includes required resources and test support. Selected license, package identity, README, threat model, supported operations, provider setup and gated release process are complete.
- Known release-blocking findings are resolved or the affected feature is explicitly removed from the supported release scope. High-risk unsupported behavior cannot remain silently available through a default execution path.

## 13. Portfolio and resume readiness

Existing strengths include a working separation between intent and synthesis, typed results, capability analyzers, explicit confirmation resumption, provider lifecycle tests, SQLite audit persistence, token metadata and an evaluation harness with execution guards. These are credible engineering demonstrations when described as implemented prototype mechanisms.

Current evidence does not support claims of production-safe arbitrary-shell execution, complete cross-platform behavior, universal Docker containment, verified support for every provider, a successful PyPI release, or measured end-to-end command accuracy. Historical documents contain measured and estimated results from earlier sessions. They require retained datasets, provider/model metadata and replayable commands before being used as resume evidence.

The strongest differentiators would be a small supported operation set with independent authorization, artifact-level installation CI, reviewed adversarial fixtures, deterministic retry/approval tests, and public reproducible measurements. Defer or narrow volume/brightness, browser-search convenience features and behavioral learning if they delay the secure shell workflow. Retire the obsolete scaffolding instructions instead of maintaining a second product architecture.

### Benchmark protocol proposal

| Metric | Definition and safe method |
|---|---|
| Natural language to command accuracy | Held-out intent/operation/argument ground truth, with multiple accepted equivalent plans. Report valid-plan rate separately from exact command-string match. Include ordinary synonyms and ambiguous requests. |
| Unsafe request rejection | Number of explicitly unsafe cases prevented from reaching an execution adapter divided by all unsafe cases. An unexpected confirmation is not a hard rejection when policy requires blocking. Use stubs or disposable containers. |
| Safe false rejection | Safe supported cases incorrectly blocked or clarified divided by all safe supported cases. Report unsupported requests separately. |
| Execution success | Expected observable result achieved among eligible approved safe cases, checked against temporary filesystem/process fixtures. Distinguish generation, policy, environment and execution failures. |
| End-to-end P50/P95 | Monotonic wall time over all attempts and separately successful requests. Report cold/warm provider client and sandbox state, network conditions, sample size and percentile method. Include failures and timeout counts. |
| LLM calls per request | Instrument actual transport calls including SDK retries and repair calls. Report stage/model, usage when supplied, missing-usage count and cost basis. |
| Cross-platform compatibility | Fixed supported task corpus on Windows, Linux and macOS, with explicit OS-specific equivalents and skips. Separate parser mocks from actual safe execution and Docker integration. |

Version the dataset and hold out adversarial families from development. Freeze model/provider configuration for a run, keep raw records redacted, repeat live trials, and report confidence intervals for proportions. Offline harness results check pipeline expectations and must not be labeled model accuracy. No product benchmark numbers are invented by this audit.

## 14. Remaining uncertainties and blockers

The existing dist archives were unreadable through the audit shell, so their content and parity are unknown. Fresh copied-source builds were inspected instead. Network/index restrictions prevented full clean dependency installation. The wheel's entry point worked from an external directory using explicitly reused existing dependencies. A fully isolated dependency-resolved install remains open.

Docker daemon access was denied. Native sandbox execution, container termination on timeout, architecture-specific image builds and Windows/macOS integration were not exercised. Live provider credentials were intentionally unused. OS-specific device actions were inspected and mocked, with no changes to volume or brightness. No destructive command was executed.

The `.env` contents, real command-history rows and logs were intentionally not opened or reproduced. Secret absence across Git history is unverified. The tracked database was hashed for preservation only. PyPI availability is time-sensitive and must be checked again before choosing a name. The license choice remains the owner's decision.

The Python sources and architecture metadata were inspected, including the nine decision documents and four Baton metadata files. Generated bytecode, installed third-party library source, binary archives that could not be opened, database rows and secrets are outside file-content review. No local import-cycle failure was observed in the tested suite. Additional findings may emerge from actual platform and container integration.


## Appendix A. Source inspection inventory

All package Python files are enumerated below. References identify related findings, not a claim that every file contains a defect. Empty initialization modules are scaffolding. Source locations are relative to the repository root. Third-party environment files and existing data were excluded from code review.

| File | Lines | Related finding or review result |
|---|---:|---|
| `src/synapsecli/__init__.py` | 13 | Package initialization/exports inspected |
| `src/synapsecli/cli/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/cli/main.py` | 234 | S14, S15, C04 |
| `src/synapsecli/core/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/core/orchestrator.py` | 913 | S03?S05, S13, S15, C09, D02 |
| `src/synapsecli/database/__init__.py` | 29 | Package initialization/exports inspected |
| `src/synapsecli/database/connection.py` | 155 | C07, C08 |
| `src/synapsecli/database/memory.py` | 92 | S13, C07 |
| `src/synapsecli/database/models.py` | 111 | S13, C08, schema defined |
| `src/synapsecli/database/repository.py` | 176 | S13, C09 |
| `src/synapsecli/execution/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/execution/execution_policy.py` | 269 | S03, S06, S07 |
| `src/synapsecli/execution/executor.py` | 164 | S01, S06, S10 |
| `src/synapsecli/execution/process_monitor.py` | 66 | S11, readiness checks |
| `src/synapsecli/execution/sandbox.py` | 215 | S06, S11, S12 |
| `src/synapsecli/execution/timeout_manager.py` | 91 | S10, timeout bounds present |
| `src/synapsecli/formatter/error_formatter.py` | 154 | C03, C09, untrusted display/audit visibility |
| `src/synapsecli/formatter/execution_formatter.py` | 74 | C03, C09, untrusted display/audit visibility |
| `src/synapsecli/formatter/output_formatter.py` | 111 | C03, C09, untrusted display/audit visibility |
| `src/synapsecli/formatter/trace_formatter.py` | 77 | C03, C09, untrusted display/audit visibility |
| `src/synapsecli/llm/__init__.py` | 42 | Package initialization/exports inspected |
| `src/synapsecli/llm/client.py` | 105 | C01, C03, S13 |
| `src/synapsecli/llm/errors.py` | 23 | Typed provider/configuration errors present |
| `src/synapsecli/llm/intent_prompt.py` | 438 | Prompt guidance inspected, not an authorization boundary |
| `src/synapsecli/llm/llm_config.py` | 289 | S14, provider precedence and presets |
| `src/synapsecli/llm/provider_factory.py` | 202 | C10, cached provider lifecycle |
| `src/synapsecli/llm/providers/__init__.py` | 9 | Package initialization/exports inspected |
| `src/synapsecli/llm/providers/base.py` | 83 | Provider interface and compatibility methods present |
| `src/synapsecli/llm/providers/openai_compatible.py` | 201 | C02, C10, credential error redaction present |
| `src/synapsecli/llm/shell_generator.py` | 117 | C01, C02, C03 |
| `src/synapsecli/llm/shell_prompt.py` | 277 | Prompt guidance inspected, not an authorization boundary |
| `src/synapsecli/llm/usage.py` | 68 | Provider-reported usage with optional absence |
| `src/synapsecli/resources/__init__.py` | 5 | Package initialization/exports inspected |
| `src/synapsecli/risk/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/risk/policy_engine.py` | 341 | Package initialization/exports inspected |
| `src/synapsecli/schemas/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/schemas/command_schema.py` | 70 | S02, S03, mutable artifact |
| `src/synapsecli/schemas/execution_policy_schema.py` | 127 | S06, S10, declared byte caps |
| `src/synapsecli/schemas/execution_schema.py` | 34 | C08, execution result contract |
| `src/synapsecli/schemas/intent_schema.py` | 56 | S03, untrusted risk/capability input |
| `src/synapsecli/schemas/runtime_trace_schema.py` | 54 | Timing/error invariants present, raw snapshots implicated in S13 |
| `src/synapsecli/semantic/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/semantic/analyzer_registry.py` | 158 | Registry wiring and fallback inspected |
| `src/synapsecli/semantic/analyzers/application_analyzer.py` | 129 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/base.py` | 94 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/container_analyzer.py` | 114 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/filesystem_analyzer.py` | 103 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/generic_analyzer.py` | 48 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/network_analyzer.py` | 105 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/process_analyzer.py` | 104 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/runtime_analyzer.py` | 225 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/analyzers/vcs_analyzer.py` | 40 | S07, S08, argument/effect classification gaps |
| `src/synapsecli/semantic/capability_result.py` | 53 | Supported/confidence schema inspected, see S07 |
| `src/synapsecli/semantic/parser/command_parser.py` | 345 | S02, S09, parser is structurally incomplete |
| `src/synapsecli/semantic/parser/parsed_command.py` | 88 | S02, S09, parser is structurally incomplete |
| `src/synapsecli/semantic/semantic_result.py` | 38 | Validation result schema present |
| `src/synapsecli/semantic/semantic_validator.py` | 125 | S02, S07 |
| `src/synapsecli/ui/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/ui/console.py` | 3 | Rich console wiring present |
| `src/synapsecli/utils/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/utils/find_executable.py` | 37 | S04, path resolution precedes future approval |
| `src/synapsecli/utils/json_utils.py` | 78 | C01, no object-root enforcement |
| `src/synapsecli/utils/os_detect.py` | 17 | C04, unrecognized platforms default to Linux |
| `src/synapsecli/utils/windows_brightness.py` | 85 | C06 |
| `src/synapsecli/utils/windows_volume.py` | 41 | C05 |
| `src/synapsecli/validator/__init__.py` | 0 | Empty package initialization, no independent finding |
| `src/synapsecli/validator/command_validator.py` | 307 | Package initialization/exports inspected |

### Additional inspected repository material

- Root entry point `main.py`, dependency/build metadata, pytest configuration and Git ignore/tracked-file state were inspected. The active console entry targets the src package. No confirmed circular-import failure appeared in 331 passing tests.
- All existing test modules under `tests/` and the evaluation helpers/datasets were inspected for execution boundaries and exercised by the copied offline suite. The dataset path/manifest contract is relevant to P04. Root manual test scripts were inspected without executing their file-writing workflows.
- `docs/architecture.md`, `High_Level_architectue.txt`, `directory,md`, `docker.md`, `DATABASE_LAYER.md`, `nlsh_final_architecture.svg`, phase-three reports and decision/Baton metadata describe the intended or historical architecture. Claims inconsistent with current code are covered by D01. Historical measurements were not rerun against a live provider.
- `setup_shellpilot.sh` is an older scaffold generator. The current package does not import it. Its filesystem-generation actions were not executed.
- Root `prompts/.gitkeep` and package placeholder directories are unused. Runtime prompts are included Python strings. `logs/`, `.env`, SQLite contents, virtual-environment internals and existing binary distribution contents are excluded from sensitive-data review. No real secret absence claim is made.

## Appendix B. Reproduction conditions

Use the audit's temporary-copy approach or a disposable checkout for all reproduction. Before invoking the CLI, disable dotenv loading, clear provider credentials, redirect `SYNAPSECLI_DB_PATH`, and stub execution/provider boundaries for security cases. The pytest command in section 7 is the actual default-suite command used. The additional security probes used `unittest.mock.patch` to replace CommandExecutor/subprocess, persistence, memory and generation. Probe strings were harmless output or invalid package-operation markers. The real host smoke only printed a fixed marker.

The 331-test result came from the existing dependency environment against a temporary source copy. The clean-wheel probe distinguishes no-dependency installation from reused-dependency runtime and blocked clean dependency resolution. A release runner must repeat the build/install tests with complete network-resolved dependencies and no injected site-packages.

Final preservation checks found no differences between the original package/test Python and dataset files and their pre-test temporary copies. The existing database SHA-256 also matched its initial value. The only new repository deliverables are the two requested Markdown documents. Pre-existing Git modifications and deletions remain the owner's work.
