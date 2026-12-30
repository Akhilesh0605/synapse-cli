# Proposed cost-aware zero-or-one LLM architecture

**Status:** design proposal and isolated experiment target. It does not replace the production pipeline yet.

## Goals and invariants

1. Use **zero provider completions** for exact, locally recognizable operations.
2. Use **one structured completion maximum** for ordinary supported requests needing semantic interpretation.
3. Never require a second LLM call to turn an interpreted request into a shell command.
4. Never execute a model-generated shell string in the new path.
5. Derive support, risk floor, OS support, effects, confirmation, timeout, retry and adapter locally.
6. Route local and model-derived proposals through the same deterministic dispatcher.
7. Fail closed on unsupported operation IDs, invalid/incomplete arguments, ambiguity, validation errors, provider errors, timeouts and approval/artifact mismatch.
8. Add no mandatory heavy ML package, local model, service, vector database, or second persistence system.

Prompt brevity is not a security control. Neither a local pattern nor a model-selected operation is authorization.

## Architecture

```mermaid
flowchart TD
  A[CLI query] --> B[Normalize whitespace only; retain original for display]
  B --> C{Exact alias or fully anchored safe pattern?}
  C -->|match with unique typed arguments| D[Local OperationProposal]
  C -->|no match / conflict / negation / incomplete| E[Single structured interpretation request]
  E --> F{Provider response valid JSON object?}
  F -->|no| X[Reject; no repair completion]
  F -->|yes| G[Strict response envelope + operation-specific Pydantic validation]
  G -->|invalid / unsupported / incomplete| X
  G -->|valid operation| D
  G -->|clarify / unsupported| H[Render local clarification/refusal]
  D --> I[Same deterministic registry lookup and OS/effect/argument/path authorization]
  I -->|deny or approval needed| J[Block / confirm immutable normalized proposal]
  I -->|allowed| K[Adapter dispatch: stdlib or validated argv]
  J -->|approved exact proposal| K
  K --> L[Bounded output -> redaction -> local formatter/SQLite]
```

No routing stage has an execution capability. The deterministic authorizer does not trust the route’s source, operation claims, model confidence, or model explanation.

### Request lifecycle

1. Parse the query as data. Normalize only well-defined harmless formatting (for example, surrounding whitespace); retain original text for display/audit subject to privacy policy.
2. Run an exact alias table and a small set of fully anchored patterns. Extract only simple typed arguments. If two patterns apply, the request contains negation/contradiction, a wildcard/path is ambiguous, or required data is missing, do not guess: request clarification or use the one-call fallback.
3. On fallback, send a fixed system prefix and the user query plus only the relevant operation catalog. Do not inject behavioral memory by default.
4. Validate the complete JSON envelope with strict local Pydantic models (`extra="forbid"`, bounded strings/lists/numbers, no coercion for security-sensitive fields); then validate the selected operation’s specific argument model. No schema-repair or summary call.
5. Convert the validated output or local match to the same immutable normalized `OperationProposal`.
6. Apply local OS, operation, effects, target/path, environment, approval, timeout, retry, resource and output rules. Derive these values from registry code, not model fields.
7. Bind approval to a frozen canonical artifact: operation ID, validated arguments, resolved paths, cwd/root, OS/adapter version, policy version and relevant execution options. Any change invalidates approval.
8. Execute only through the authorized dispatcher. Use standard library for simple inspection. Use argv arrays with `shell=False` for explicitly supported external programs. Never route the proposal through the current generated-shell executor.
9. Bound and redact outputs, then format results locally. Do not ask a model to summarize them.
10. Persist only privacy-approved, redacted, minimal audit data. Behavioral memory is off by default and is not used for routing or authorization.

## Structured response contract

The model returns only the following envelope. The operation identifier and arguments are untrusted proposals; application code supplies everything else.

```json
{
  "response_type": "operation",
  "operation_id": "fs.list_dir",
  "arguments": {"path": "."},
  "clarification": null
}
```

Other response types are `clarify` and `unsupported`; an optional `answer` response may be enabled only for a deliberately scoped, non-executing answer feature. Clarification is bounded, contains a user-facing question and missing-field identifiers, and cannot carry executable arguments. An `operation` requires a supported operation ID and a complete typed argument object. No extra properties are accepted. Null/empty/wrong-root JSON, unknown enum values, missing required arguments, oversize outputs and type/coercion errors are controlled rejection outcomes, never execution.

Illustrative outer model:

```python
class Interpretation(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    response_type: Literal["operation", "clarify", "unsupported"]
    operation_id: OperationId | None
    arguments: dict[str, object]
    clarification: Clarification | None
```

The actual implementation must use discriminated/operation-specific schemas or validate `arguments` immediately against a registry-mapped `BaseModel`; `dict[str, object]` alone is not the trust boundary. Cross-field validators enforce that `operation` has an ID and arguments, while non-operation responses have no executable operation data. Provider-native JSON Schema/structured output is used only where the configured adapter advertises support; all providers receive the same strict local validation. Do not silently retry a refusal, malformed output, timeout or unsupported result.

The compact prompt has a stable policy/instruction prefix and only the selected operation definitions in its variable catalog suffix. The model chooses operation and typed arguments and, when needed, a clarification. It is not asked for risk, confidence, OS, shell text, execution permission, effects, approval, timeout, retry, or an explanation the application can derive.

## Deterministic operation registry

### Required registry fields

Every entry is immutable application-owned metadata:

```text
operation_id
argument_model
supported_os
effects (read/write/network/process/device)
minimum_risk
confirmation_policy
argument/path constraints
adapter identifier
timeout and output limits
retry policy (normally never)
capability/policy version
```

Model output cannot add or alter registry entries. Unsupported OS/adapter and unknown arguments deny before execution. Paths are parsed once, normalized against an explicit root, checked for traversal and symlink/reparse-point policy, then frozen into the approval artifact. File reads are size-limited; directory listings and search have result caps. External program path is resolved before approval, and arguments are individual argv values.

### Initial candidate catalog (read-only; implementation decision required)

This is a bounded starting proposal, not a claim that every operation is already safe or supported. Each row must receive an implementation and adversarial review before activation. All operations have `write=false`; network is false except where explicitly stated (none in this first catalog). Default timeout is 5 seconds for stdlib reads and 10 seconds for an external read-only query; output is bounded (for example, 64 KiB, operation-specific).

| Operation ID | Typed arguments / constraints | OS | Effects; minimum policy | Adapter |
|---|---|---|---|---|
| `fs.list_dir` | `path: WorkspaceRelativePath="."`; bounded depth/items; no symlink traversal | Windows/Linux/macOS | filesystem read; LOW; no confirmation inside allowed root | `pathlib`, bounded sort/output |
| `fs.stat` | `path: WorkspaceRelativePath`; no following symlink unless policy explicitly allows | Windows/Linux/macOS | filesystem metadata read; LOW | `pathlib`/`os.stat` with explicit link policy |
| `fs.read_text` | `path: WorkspaceRelativePath`; explicit encoding policy; maximum bytes; reject binary/oversize | Windows/Linux/macOS | content read; MEDIUM; confirm if policy classifies file as sensitive | bounded Python file read |
| `fs.search_names` | `root: WorkspaceRelativePath`; literal `name` or allowlisted glob; max results; no arbitrary regex | Windows/Linux/macOS | metadata read; LOW; traversal-free | bounded `os.scandir` traversal |
| `system.platform` | no arguments | Windows/Linux/macOS | local system information; LOW | `platform`, `sys` |
| `system.disk_usage` | `path: WorkspaceRelativePath="."`; root-bound | Windows/Linux/macOS | filesystem metadata read; LOW | `shutil.disk_usage` |
| `runtime.python` | no arguments | Windows/Linux/macOS | current interpreter metadata; LOW | `sys`, `platform` |
| `runtime.executable` | no arguments; return redacted basename or explicit full-path policy | Windows/Linux/macOS | local runtime metadata; LOW | `sys.executable` |
| `git.status` | optional repository root beneath workspace; no user-provided flags | Windows/Linux/macOS | repository read; LOW | resolved `git` executable; fixed argv, no shell |
| `git.diff_summary` | repository root; staged/unstaged enum; bounded output; no external diff/textconv | Windows/Linux/macOS | repository content read; MEDIUM; explicit request | fixed `git diff --stat --no-ext-diff --no-textconv`, argv |
| `git.log_summary` | repository root; `limit: 1..20`; fixed fields only | Windows/Linux/macOS | repository history read; MEDIUM | fixed `git log` format and bounded output |
| `docker.containers` | optional running/all enum only | Windows/Linux/macOS when Docker CLI/daemon supported | local daemon inventory read; MEDIUM; may disclose local names | resolved `docker`, fixed `ps --format json` argv |
| `docker.images` | no filters in v1, or validated literal repository filter | Windows/Linux/macOS when Docker CLI/daemon supported | local daemon inventory read; MEDIUM | fixed `images --format json` argv |
| `docker.inspect` | validated container/image identifier; no format/template input; bounded fields | Windows/Linux/macOS when Docker CLI/daemon supported | local daemon metadata read; MEDIUM; explicit target required | fixed `inspect` argv; local allowlisted field selection |

Risk labels above are minimums and never override a stricter deterministic rule. The application may require confirmation for a lower-risk operation due to protected path, output sensitivity, repository scope or user settings. This initial list intentionally excludes writes, process launch, package installation, network fetch, Git mutation, Docker mutation, arbitrary shell/Python/Node execution, browser/device actions and unrestricted recursive search. These are reported as excluded functionality, not silently translated into a shell command.

### Authorization and execution boundary

The local router and the model adapter call the same `authorize(proposal, context)` interface. It resolves the registry entry, checks OS, strict argument validation, effects, path/root, executable resolution, support policy and any user constraints. It returns an `AuthorizedOperation` only on success; the dispatcher accepts only that typed object plus a matching approval artifact when required. Denied, dry-run, sandbox-required, unsupported or mismatched artifacts produce zero adapter calls.

For this read-only catalog, Python built-ins are preferred. Git/Docker are the only initial subprocess candidates and run as argv arrays, no shell, fixed subcommands and flags, a minimal environment, explicit cwd, bounded stdout/stderr, fixed timeout, no retry, and no fallback to a shell. Missing programs/daemon, nonzero status, timeout and invalid output are reported locally and fail closed. External adapters must be tested with fake executables and mocked boundaries before safe disposable integration.

## Local deterministic routing

Routing uses an explicit alias map and fully anchored patterns over normalized input. Examples to evaluate (not yet adopted as proven rules):

```text
^show (the )?current directory$             -> fs.list_dir(path=".")
^(list|show) files in (the )?current directory$ -> fs.list_dir(path=".")
^show git status$                             -> git.status(root=".")
^what python version is installed$             -> runtime.python()
```

These are deliberately narrow. “Show files and remove backups”, “show everything except…”, a path followed by qualifiers, negation, quoted shell text, multiple operations, or more than one matching template must not hit a broad substring rule. Exact aliases and extraction templates are unit-tested against paraphrases, near misses, contradictory/negated requests, Unicode, whitespace, case changes, path traversal, options beginning with `-`, shell metacharacters and OS-specific words. A local match is a proposal—not permission—and passes the same authorization and confirmation checks as a model result.

Ambiguous requests receive a locally rendered clarification or one structured clarification request (depending on whether the missing choice can be named deterministically). Unsupported operations produce a local unsupported response if confidently identified; otherwise one structured request may return `unsupported`/`clarify`. Never guess an operation by semantic similarity. Optional retrieval can only suggest candidate operation IDs for a later explicit classifier/validator; it never authorizes or dispatches.

## Context, provider, and memory policy

- Default memory injection is removed from the new request path. Privacy-preserving memory is a separately enabled opt-in, bounded by both record count and bytes, redacted before persistence/use, user-visible, and never an authorization or routing source.
- Prompt caching is a provider-specific optimization behind capability checks; preserve a stable instruction prefix and put request/catalog data in a separate suffix. No provider failover or silent model upgrade.
- Configure one provider/model per request; use explicit connect/read/request timeout, one logical generation attempt, SDK retries set to zero for the new adapter, and a documented completion-token ceiling appropriate to the envelope. Enforce a total wall-clock and estimated spend budget before sending. A budget/error outcome is surfaced.
- Count logical completion calls separately from actual HTTP sends/retries. Missing provider token usage/cost remains `null`. Use local rendering, no generation repair and no result summarization call.
- Keep existing provider abstraction, configuration precedence, SQLite, CLI entry point and reusable tests unless a narrowly scoped adapter is needed.

## Migration, packaging and security

No production rewrite is part of this proposal. First build a prototype only under `tests/evaluation/architecture/` (or an equivalently isolated test-only package), with fake providers, fake clocks and mocked adapters. Never import it from CLI/orchestrator or add an execution path from the installed package. Compare operation proposals, not shell strings. All execution boundaries in experiments are mocked; disposable filesystem fixtures are permitted.

After passing gates, move reviewed models/registry/dispatcher into `src/synapsecli/operations/`, `schemas/`, and `execution/` behind a deliberate feature switch, retaining old source until migration tests pass. Then switch only supported requests; keep the old arbitrary-shell route disabled by default rather than as a hidden fallback. Update docs, package metadata and migration in the separately gated release work. Existing SQLite and provider setup remain; memory defaults must change only with an explicit privacy migration and tests. Unsupported catalog features must be stated in release notes.

Security gates before production routing: immutable approval binding; canonical path and symlink/reparse-point checks; same authorization dispatcher for local/model proposals; no generated shell; no model-controlled risk/permissions; no changed-plan approval reuse; explicit sandbox requirements and no host fallback; minimal child environment; output/time/process bounds; credential/secret redaction at every sink; fail-closed behavior; confirmation tests; and OS/adapter tests. These implement the P0 findings in `AUDIT_REPORT.md`; prompt optimization does not waive them.
