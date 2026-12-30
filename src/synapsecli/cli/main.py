import sys

import typer
import webbrowser

from rich.prompt import Confirm

from synapsecli.ui.console import console
from synapsecli.core.orchestrator import process_query, execute_confirmed
from synapsecli.formatter.output_formatter import format_response
from synapsecli.database.connection import create_tables
from synapsecli.llm.errors import LLMConfigurationError, LLMProviderError
from synapsecli.llm.llm_config import (
    ENV_API_KEY,
    ENV_BASE_URL,
    ENV_INTENT_MODEL,
    ENV_MODEL,
    ENV_PROVIDER,
    ENV_SHELL_MODEL,
    LLMConfig,
    PROVIDER_PRESETS,
)

# The CLI is the application boundary: it is responsible for loading a local
# .env file.  The library layer stays environment-agnostic.
try:  # pragma: no cover - trivial import guard
    from dotenv import load_dotenv
    load_dotenv()
except Exception:  # pragma: no cover
    pass

app = typer.Typer(
    add_completion=True,
    help="Natural-language to shell-command engine.",
)

# Commands that are dispatched directly; anything else is treated as a query
# for the default ``run`` command.
_RESERVED_COMMANDS = {"run", "config"}
_TOP_LEVEL_FLAGS = {"--help", "-h", "--install-completion", "--show-completion"}


def _normalize_argv(argv) -> list:
    """Prepend ``run`` when the first token is not a command or global flag.

    This keeps ``synapse "open calculator"`` working while adding
    ``synapse config``.
    """
    args = list(argv)
    if args and args[0] not in _RESERVED_COMMANDS and args[0] not in _TOP_LEVEL_FLAGS:
        return ["run", *args]
    return args


def _process(query: str, *, force_confirm: bool = False) -> dict:
    """Run the pipeline, converting LLM config errors into a clean message."""
    try:
        return process_query(query, force_confirm=force_confirm)
    except LLMConfigurationError as exc:
        console.print()
        console.print(f"[bold red]{exc}[/bold red]")
        console.print()
        raise typer.Exit(code=2) from None
    except LLMProviderError as exc:
        console.print()
        console.print(f"[bold red]LLM request failed:[/bold red] {exc}")
        console.print()
        raise typer.Exit(code=3) from None


def _resume(pending_response: dict) -> dict:
    """Execute the approved artifact without re-running the LLMs."""
    try:
        return execute_confirmed(pending_response)
    except LLMConfigurationError as exc:
        console.print()
        console.print(f"[bold red]{exc}[/bold red]")
        console.print()
        raise typer.Exit(code=2) from None
    except LLMProviderError as exc:
        console.print()
        console.print(f"[bold red]LLM request failed:[/bold red] {exc}")
        console.print()
        raise typer.Exit(code=3) from None


@app.command()
def run(
    query: str,
    debug: bool = typer.Option(False, "--debug", "-d", help="Show pipeline trace")
):
    create_tables()
    console.print(f"[bold cyan]Received Query[/bold cyan] : {query}")

    result = _process(query)

    # Handle confirmation before formatting.  Approval executes the exact
    # validated artifact that was shown; the pipeline (and therefore the
    # LLMs) is not re-run.
    if result.get("status") == "require_confirmation":
        format_response(result, debug=debug)
        proceed = Confirm.ask("Proceed?", default=False)
        if not proceed:
            console.print("\n  [dim]Cancelled.[/dim]\n")
            return
        result = _resume(result)
        if result.get("status") == "require_confirmation":
            console.print("\n  [dim]Could not proceed — approval loop detected.[/dim]\n")
            return

    # Handle web navigation
    if result.get("status") == "web_navigation":
        url = result.get("url")
        if url:
            webbrowser.open(url)

    # Final formatted output
    format_response(result, debug=debug)


@app.command()
def config() -> None:
    """Show and explain SynapseCLI LLM provider configuration.

    SynapseCLI never ships, stores, or prints credentials. Configure a
    provider through environment variables (or a local .env file) and the
    pipeline reads them at run time.

    Environment variables:

      SYNAPSECLI_PROVIDER        provider name (groq, openai, openrouter,
                                 together, fireworks, mistral, google,
                                 ollama, custom)
      SYNAPSECLI_API_KEY         API key/token
      SYNAPSECLI_BASE_URL        OpenAI-compatible base URL
      SYNAPSECLI_MODEL           default model
      SYNAPSECLI_INTENT_MODEL    model for intent classification
      SYNAPSECLI_SHELL_MODEL     model for shell synthesis

    Credential precedence: explicit configuration -> SYNAPSECLI_API_KEY ->
    provider-specific variable (e.g. GROQ_API_KEY_2) -> missing.

    Base URL precedence: explicit configuration -> SYNAPSECLI_BASE_URL ->
    provider-specific variable -> preset default.

    Model precedence: SYNAPSECLI_MODEL, then SYNAPSECLI_INTENT_MODEL /
    SYNAPSECLI_SHELL_MODEL override it for their stage.
    """
    _print_config()


def _print_config() -> None:
    cfg = LLMConfig.from_env()
    provider = cfg.provider_name()

    console.print()
    console.print("[bold cyan]SynapseCLI LLM provider configuration[/bold cyan]")
    console.print()
    console.print(
        "SynapseCLI does not ship or store credentials. Configure a provider "
        "with environment variables (or a local .env file); the pipeline reads "
        "them at run time."
    )
    console.print()

    base_url = model = intent_model = shell_model = "<not set>"
    api_key = "missing"
    error = None
    try:
        base_url = cfg.resolve_base_url() or "<not set>"
        model = cfg.resolve_model() or "<not set>"
        intent_model = cfg.resolve_intent_model() or "<not set>"
        shell_model = cfg.resolve_shell_model() or "<not set>"
        api_key = "set (hidden)" if cfg.resolve_api_key() else "missing"
    except LLMConfigurationError as exc:
        error = str(exc)

    console.print("[bold]Currently resolved:[/bold]")
    console.print(f"  provider     : {provider}")
    console.print(f"  base_url     : {base_url}")
    console.print(f"  model        : {model}")
    console.print(f"  intent_model : {intent_model}")
    console.print(f"  shell_model  : {shell_model}")
    console.print(f"  api_key      : {api_key}")
    if error:
        console.print()
        console.print(f"[red]{error}[/red]")

    console.print()
    console.print("[bold]Environment variables:[/bold]")
    for name, description in (
        (ENV_PROVIDER, "provider name"),
        (ENV_API_KEY, "API key/token"),
        (ENV_BASE_URL, "OpenAI-compatible base URL"),
        (ENV_MODEL, "default model"),
        (ENV_INTENT_MODEL, "intent-classification model"),
        (ENV_SHELL_MODEL, "shell-synthesis model"),
    ):
        console.print(f"  {name:<26} {description}")

    console.print()
    console.print("[bold]Credential precedence:[/bold]")
    console.print("  explicit configuration -> SYNAPSECLI_API_KEY ->")
    console.print("  provider-specific key -> missing credential")

    console.print()
    console.print("[bold]Known providers:[/bold]")
    for name in sorted(PROVIDER_PRESETS):
        preset = PROVIDER_PRESETS[name]
        base = preset.base_url or "(set SYNAPSECLI_BASE_URL)"
        if not preset.requires_api_key:
            keys = "not required"
        elif preset.api_key_env_vars:
            keys = ", ".join(preset.api_key_env_vars)
        else:
            keys = "SYNAPSECLI_API_KEY"
        console.print(f"  {name:<12} {base}")
        console.print(f"  {'':<12} keys: {keys}")

    console.print()
    console.print(
        "Example (custom OpenAI-compatible endpoint):\n"
        "  SYNAPSECLI_PROVIDER=custom\n"
        "  SYNAPSECLI_BASE_URL=https://example.com/v1\n"
        "  SYNAPSECLI_API_KEY=<your-key>\n"
        "  SYNAPSECLI_MODEL=<your-model>"
    )
    console.print()


def main(argv=None) -> None:
    """Console entry point (``synapse``)."""
    raw = list(sys.argv[1:] if argv is None else argv)
    app(args=_normalize_argv(raw), prog_name="synapse")
