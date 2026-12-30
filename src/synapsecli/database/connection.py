"""Database connection and session management.

The engine is created lazily so that:

* importing the package never touches the filesystem
* applications (and tests) can point the package at a different database
  via :func:`configure_database` or the ``SYNAPSECLI_DATABASE_URL`` /
  ``SYNAPSECLI_DB_PATH`` environment variables

No repository-relative paths are used: the default location is a per-user
data directory so an installed ``pip`` package never writes into
``site-packages``.
"""

from __future__ import annotations

import os
from contextlib import contextmanager
from typing import Optional

from sqlalchemy import create_engine, inspect, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

DEFAULT_DB_FILENAME = "synapsecli.db"
APP_DIR_NAME = "SynapseCLI"

_engine: Optional[Engine] = None
_SessionLocal: Optional[sessionmaker] = None


def _user_data_dir() -> str:
    """Return a per-user data directory appropriate for the platform."""
    if os.name == "nt":
        base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    else:
        base = os.environ.get("XDG_DATA_HOME") or os.path.join(
            os.path.expanduser("~"), ".local", "share"
        )
    return os.path.join(base, APP_DIR_NAME)


def default_database_url() -> str:
    """Resolve the default database URL.

    Precedence:
        1. ``SYNAPSECLI_DATABASE_URL`` (full SQLAlchemy URL)
        2. ``SYNAPSECLI_DB_PATH`` (filesystem path)
        3. per-user data directory
    """
    explicit_url = os.environ.get("SYNAPSECLI_DATABASE_URL")
    if explicit_url:
        return explicit_url

    explicit_path = os.environ.get("SYNAPSECLI_DB_PATH")
    if explicit_path:
        path = os.path.abspath(explicit_path)
    else:
        path = os.path.join(_user_data_dir(), DEFAULT_DB_FILENAME)

    return "sqlite:///" + path.replace("\\", "/")


def configure_database(url: Optional[str] = None) -> Engine:
    """(Re)configure the global engine.

    Passing ``None`` uses :func:`default_database_url`.  Intended for
    embedding applications and tests so the package does not depend on
    repository layout or developer configuration.
    """
    global _engine, _SessionLocal

    database_url = url or default_database_url()

    if database_url.startswith("sqlite:///") and not database_url.endswith(":memory:"):
        path = database_url[len("sqlite:///") :]
        parent = os.path.dirname(path)
        if parent:
            os.makedirs(parent, exist_ok=True)

    connect_args = {"check_same_thread": False} if database_url.startswith("sqlite") else {}
    _engine = create_engine(database_url, connect_args=connect_args, echo=False)
    _SessionLocal = sessionmaker(autocommit=False, autoflush=False, bind=_engine)
    return _engine


def reset_database() -> None:
    """Drop the configured engine (used by tests to isolate state)."""
    global _engine, _SessionLocal
    if _engine is not None:
        _engine.dispose()
    _engine = None
    _SessionLocal = None


def get_engine() -> Engine:
    if _engine is None:
        configure_database()
    assert _engine is not None
    return _engine


@contextmanager
def get_db() -> Session:
    """Context manager for safe database session handling."""
    if _SessionLocal is None:
        configure_database()
    assert _SessionLocal is not None
    session = _SessionLocal()
    try:
        yield session
        session.commit()
    except Exception:
        session.rollback()
        raise
    finally:
        session.close()


def _ensure_columns(engine: Engine) -> None:
    """Additive, idempotent migration for existing SQLite databases.

    ``Base.metadata.create_all`` creates missing tables but never alters an
    existing one.  This keeps older local databases usable after the audit
    columns were introduced without a full migration framework.
    """
    if engine.dialect.name != "sqlite":
        return

    inspector = inspect(engine)
    if "command_history" not in inspector.get_table_names():
        return

    existing = {column["name"] for column in inspector.get_columns("command_history")}
    additions = {
        "confirmation_required": "BOOLEAN",
        "audit_json": "TEXT",
        "error_message": "TEXT",
    }

    with engine.begin() as connection:
        for name, ddl_type in additions.items():
            if name not in existing:
                connection.execute(
                    text(f"ALTER TABLE command_history ADD COLUMN {name} {ddl_type}")
                )


def create_tables() -> None:
    """Create all tables and apply additive migrations."""
    from synapsecli.database.models import Base

    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    _ensure_columns(engine)
