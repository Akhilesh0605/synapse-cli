# Synapse CLI

Synapse CLI is an experimental Python command-line assistant that interprets natural-language requests, proposes shell commands, applies local policy and validation checks, and can execute supported requests through host or Docker-backed paths.

> **Project status:** Experimental. Development is paused.

I've decided to pause active development of Synapse CLI to focus on other projects and research. The repository remains open to community contributions. Feel free to fork the project, report issues, suggest improvements or submit pull requests. There is no guaranteed timeline for reviewing contributions.

This project is not production-ready, and its command-validation and execution boundaries have known limitations. Do not use it to run untrusted or destructive requests.

## What is implemented

- A Typer-based `synapse` command with natural-language query shorthand, `run`, `config`, and optional debug traces.
- A provider abstraction for OpenAI-compatible endpoints, with presets for Groq, OpenAI, OpenRouter, Together, Fireworks, Mistral, Google, Ollama, and custom endpoints. Presets are configuration conveniences, not a guarantee that every provider/model combination has been verified.
- Two-stage generation for shell requests: an intent response followed by shell-command generation. Some execution failures can trigger up to two repair-generation attempts.
- Pydantic schemas, intent policy checks, command validation, semantic/capability analysis, execution policy, and confirmation/resume handling.
- Host execution and an optional Docker execution path, depending on the selected policy.
- SQLite persistence for command history and pipeline traces, plus behavioral memory used as request context.
- Offline evaluation datasets and a live evaluation harness that is opt-in and mocks shell/browser/device side effects.

This is the current implementation, not the proposed operation-registry design. The zero-or-one-call architecture, deterministic local routing, typed operation registry, and compact structured operation generation described in the optimization documents are **proposals only** and are not the default execution path.

## Architecture and request flow

For a typical shell request, the current pipeline is:

1. The CLI loads local environment configuration and initializes SQLite.
2. The orchestrator reads behavioral memory and may add it to the intent request.
3. The configured provider generates a structured intent.
4. Local policy may block, clarify, or require confirmation.
5. For shell requests, a second provider call generates a shell command.
6. Static command validation, semantic capability checks, and execution policy run.
7. The CLI may request confirmation, then execution uses the host or Docker path selected by policy.
8. Results, traces, and command history may be written to SQLite; eligible successful commands update behavioral memory.

AI-answer and some non-shell branches differ. Confirmation resume reuses the pending artifact and does not repeat generation. Model labels and prompt instructions are not authorization controls.

## Technology

- Python 3.10+
- Typer and Rich for the CLI
- Pydantic for request/response schemas
- SQLAlchemy and SQLite for local persistence
- OpenAI Python SDK through the provider abstraction
- pytest for offline tests
- Docker is an optional external runtime dependency for the sandbox path; it is not installed by the Python package

## Installation and local setup

From a checkout, with Python 3.10 or newer:

```console
python -m venv .venv
```

Activate the environment:

```powershell
# Windows PowerShell
.\.venv\Scripts\Activate.ps1
```

```console
# Linux or macOS
source .venv/bin/activate
```

Install the package and development tools:

```console
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

The editable install exposes the `synapse` command. The repository also has a source-tree entry point, `python main.py`.

## Provider configuration

The CLI reads provider settings from environment variables and loads a local `.env` file when available. Keep real keys out of source control; `.env` is ignored by Git.

Example for Groq (replace the placeholder locally; it is not a real key):

```powershell
$env:SYNAPSECLI_PROVIDER = "groq"
$env:GROQ_API_KEY = "replace-with-your-provider-key"
$env:SYNAPSECLI_MODEL = "openai/gpt-oss-120b"
```

```console
# Linux or macOS
export SYNAPSECLI_PROVIDER=groq
export GROQ_API_KEY=replace-with-your-provider-key
export SYNAPSECLI_MODEL=openai/gpt-oss-120b
```

The shared variables are `SYNAPSECLI_PROVIDER`, `SYNAPSECLI_API_KEY`, `SYNAPSECLI_BASE_URL`, `SYNAPSECLI_MODEL`, `SYNAPSECLI_INTENT_MODEL`, and `SYNAPSECLI_SHELL_MODEL`. Provider-specific API-key variables are also supported (for example, `OPENAI_API_KEY`). Local Ollama endpoints do not require an API key. See `synapse config` for resolved, credential-hidden configuration details.

Natural-language requests and memory context may be sent to the configured provider. Do not submit secrets or sensitive data unless you have reviewed the provider and its data-handling terms.

## Usage

These provider-free CLI commands were verified from the source checkout:

```console
synapse --help
synapse config
```

The installed command accepts a query directly or through `run`:

```console
synapse "show git status"
synapse run --debug "show files in the current directory"
```

Natural-language examples require provider configuration and may generate and execute a shell command. They are not dry runs or guarantees of read-only behavior. Review the generated request, policy, and confirmation prompt carefully; do not use these examples as authorization to run a command.

## Data and configuration

SQLite is created lazily. On Windows, the default database is under `%LOCALAPPDATA%\SynapseCLI\synapsecli.db`; on other platforms it is under `$XDG_DATA_HOME/SynapseCLI/` or `~/.local/share/SynapseCLI/`. `SYNAPSECLI_DATABASE_URL` and `SYNAPSECLI_DB_PATH` can override the location. The database may contain queries, commands, outputs, traces, and behavioral-memory records. Protect it as sensitive local data.

## Security model and limitations

The implementation has multiple policy and validation stages and asks for confirmation in some cases, but these are incomplete safeguards—not a security boundary. The current shell executor passes generated text to PowerShell, CMD, or Bash. Static and semantic checks do not fully parse or authorize all shell syntax, flags, expansions, or side effects. Some policy checks can be bypassed at direct execution boundaries, and confirmation may not remain bound to an immutable artifact after repair. Host execution runs with the user's privileges.

The Docker path applies controls such as a read-only working-directory mount, disabled container networking, resource limits, and a non-root user, but it is not used for every request. It mounts the current directory, has platform limitations, and does not make arbitrary generated commands safe. Do not treat it as complete isolation.

Command history and outputs are persisted locally; behavioral memory can be included in provider requests. Redaction and retention controls are incomplete. Browser and device actions have separate implementation paths and platform limitations. The project has not been certified as secure, and the audit identified release-blocking issues.

Use only in a disposable development environment with harmless requests. Avoid secrets, destructive operations, untrusted repositories, and production credentials. No security guarantee is made.

## Testing

Install the development extra, then run the offline suite:

```console
python -m pytest -q -m "not live"
```

Tests use temporary SQLite databases and mocks for many execution/provider boundaries. The live evaluation harness requires explicit opt-in (`--live`) and makes real provider requests; it is not part of the normal offline test command. Do not run it without reviewing its cost and data implications. No live provider requests are needed for installation, help, or config.

## Future opportunities (not implemented)

- Replace generated shell strings with a small, reviewed registry of typed operations and deterministic platform adapters.
- Add exact local routing for unambiguous common requests, then use at most one structured interpretation call for fallback.
- Bind approval to an immutable operation artifact and enforce authorization at every dispatcher/executor boundary.
- Make memory opt-in, bounded, and privacy-preserving; remove it from default provider context.
- Add explicit transport retry, timeout, output, and spend budgets; measure SDK transport attempts.
- Complete cross-platform, package, and held-out benchmark validation before any release.

These are proposals only. The project is paused; no implementation or release commitment is implied.

## Packaging and license

The repository contains packaging metadata for the `synapsecli` Python distribution, but the package has not been verified as published on PyPI. The project license has not been selected; absent a license file, no license grant should be inferred.

## Repository documentation

- `AUDIT_REPORT.md` — current-tree audit and known risks
- `IMPLEMENTATION_PLAN.md` — prior implementation plan
- `REVISED_IMPLEMENTATION_PLAN.md` — revised priorities; proposals only
- `PROPOSED_ARCHITECTURE.md` — proposed operation-oriented design
- `OPTIMIZATION_REPORT.md` and `BENCHMARK_PLAN.md` — baseline evidence and proposed evaluation
- `docs/phase3_one_call_experiment.md` and `docs/phase3_optimization_report.md` — historical experiment records
