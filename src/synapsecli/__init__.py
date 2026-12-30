"""SynapseCLI — natural-language to shell-command engine.

Importing this package is intentionally side-effect free.  It must not
require an API key, network access, database initialization, Docker, or
shell execution.

The command-line entry point is ``synapsecli.cli.main:app`` (console script
``synapse``).  The public surface is intentionally minimal.
"""

__version__ = "0.1.0"

__all__ = ["__version__"]
