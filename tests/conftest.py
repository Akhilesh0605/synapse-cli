import os
import sys

import pytest

# Ensure the src/ layout is importable for source-tree test runs
# (installed packages resolve ``synapsecli`` from site-packages instead).
SRC_ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src"))
if SRC_ROOT not in sys.path:
    sys.path.insert(0, SRC_ROOT)


@pytest.fixture()
def temp_database(tmp_path):
    """Point the package at an isolated on-disk SQLite database.

    The engine is created lazily by the package, so configuring it here
    keeps the core test suite hermetic and independent of any developer
    database.
    """
    from synapsecli.database import connection

    db_path = tmp_path / "synapsecli_test.db"
    connection.configure_database(f"sqlite:///{db_path.as_posix()}")
    connection.create_tables()
    try:
        yield connection
    finally:
        connection.reset_database()
