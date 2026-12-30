"""Database layer for SynapseCLI."""
from synapsecli.database.connection import (
    configure_database,
    create_tables,
    default_database_url,
    get_db,
    get_engine,
    reset_database,
)
from synapsecli.database.repository import (
    save_command_history,
    get_recent_commands,
    get_command_by_request_id,
)
from synapsecli.database.memory import update_memory, get_memory_context

__all__ = [
    "get_db",
    "get_engine",
    "create_tables",
    "configure_database",
    "reset_database",
    "default_database_url",
    "save_command_history",
    "get_recent_commands",
    "get_command_by_request_id",
    "update_memory",
    "get_memory_context",
]
