# Contributing

Synapse CLI is experimental and active development is paused. Community contributions are welcome, but there is no guaranteed review timeline.

## Development setup

Use Python 3.10 or newer. From the repository root:

```console
python -m venv .venv
```

Activate the environment, then install the package and development tools:

```console
python -m pip install -e ".[dev]"
```

No provider credentials are needed for the offline test suite. Never commit API keys, `.env` files, local SQLite databases, command history, or unredacted logs.

## Testing

Run the offline tests before submitting changes:

```console
python -m pytest -q -m "not live"
```

Live evaluation may contact providers and incur charges. Do not run it without explicit review and authorization; report the exact tests and commands you ran.

## Issues

Report a reproducible problem with the Python version, operating system, relevant CLI command, expected behavior, and actual behavior. Remove credentials, personal information, private paths, and database contents from logs and examples.

## Pull requests

Keep changes focused, preserve existing project conventions, and include or update tests for behavior changes. Describe the motivation, implementation, validation performed, and any security, privacy, or compatibility impact. Do not include unrelated generated files. There is no guaranteed timeline for review or merge.
