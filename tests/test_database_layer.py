"""Persistence tests — hermetic.

Uses an isolated temporary SQLite database (see the ``temp_database``
fixture).  No developer database, no LLM, no shell.
"""

import pytest

from synapsecli.database import repository
from synapsecli.database.memory import get_memory_context, update_memory
from synapsecli.database.models import PipelineTrace
from synapsecli.database.repository import (
    get_command_by_request_id,
    get_recent_commands,
    save_command_history,
)


def _sample_response(request_id="req-1", *, confirmation_required=False):
    return {
        "status": "success",
        "request_id": request_id,
        "query": "open calculator",
        "intent": {
            "action_type": "system_command",
            "intent": "open_application",
            "capability": "application.launch",
            "shell_type": "powershell",
            "risk_level": "LOW",
        },
        "command": {
            "shell_type": "powershell",
            "command": "calc.exe",
            "expected_risk": "LOW",
            "requires_confirmation": False,
        },
        "policy": {"decision": "ALLOW", "reason": "All policy checks passed."},
        "validation": {"safe": True, "violations": []},
        "semantic": {
            "safe": True,
            "capability": "application.launch",
            "analyzer": "ApplicationAnalyzer",
            "confidence": 1.0,
            "violations": [],
        },
        "execution_policy": {
            "allowed": True,
            "execution_mode": "normal",
            "requires_confirmation": confirmation_required,
            "risk_level": "LOW",
            "capability": "application.launch",
        },
        "execution": {
            "success": True,
            "stdout": "opened calculator",
            "stderr": "",
            "return_code": 0,
            "execution_time_ms": 12,
            "error_message": None,
        },
        "trace": {
            "stages": [
                {
                    "stage_name": "intent_generation",
                    "stage_order": 1,
                    "latency_ms": 5,
                    "success": True,
                },
                {
                    "stage_name": "execution",
                    "stage_order": 7,
                    "latency_ms": 12,
                    "success": True,
                },
            ]
        },
    }


def test_save_and_reload_flat_fields(temp_database):
    request_id = save_command_history(_sample_response())

    assert request_id == "req-1"

    record = get_command_by_request_id("req-1")
    assert record is not None
    assert record["query"] == "open calculator"
    assert record["intent"] == "open_application"
    assert record["action_type"] == "system_command"
    assert record["shell_type"] == "powershell"
    assert record["command"] == "calc.exe"
    assert record["risk_level"] == "LOW"
    assert record["status"] == "success"
    assert record["execution_time_ms"] == 12
    assert record["stdout"] == "opened calculator"
    assert record["return_code"] == 0
    assert record["confirmation_required"] is False


def test_structured_audit_survives_round_trip(temp_database):
    save_command_history(_sample_response())

    record = get_command_by_request_id("req-1")
    audit = record["audit"]

    assert audit["semantic"]["capability"] == "application.launch"
    assert audit["semantic"]["analyzer"] == "ApplicationAnalyzer"
    assert audit["execution_policy"]["execution_mode"] == "normal"
    assert audit["validation"]["safe"] is True
    assert audit["policy"]["decision"] == "ALLOW"
    assert len(audit["trace"]["stages"]) == 2


def test_confirmation_required_is_persisted(temp_database):
    save_command_history(
        _sample_response(request_id="req-confirm", confirmation_required=True)
    )

    record = get_command_by_request_id("req-confirm")
    assert record["confirmation_required"] is True


def test_pipeline_traces_are_persisted(temp_database):
    save_command_history(_sample_response())

    with temp_database.get_db() as session:
        traces = (
            session.query(PipelineTrace)
            .filter_by(request_id="req-1")
            .order_by(PipelineTrace.stage_order)
            .all()
        )
        stage_names = [t.stage_name for t in traces]
        execution_latency = traces[1].latency_ms

    assert stage_names == ["intent_generation", "execution"]
    assert execution_latency == 12


def test_get_recent_commands(temp_database):
    save_command_history(_sample_response(request_id="req-a"))
    save_command_history(_sample_response(request_id="req-b"))

    recent = get_recent_commands(limit=10)
    assert {r["request_id"] for r in recent} == {"req-a", "req-b"}


def test_missing_request_id_is_generated(temp_database):
    response = _sample_response()
    del response["request_id"]

    request_id = save_command_history(response)

    assert request_id
    assert get_command_by_request_id(request_id) is not None


def test_persistence_failure_is_not_swallowed(monkeypatch):
    class _Boom:
        def __enter__(self):
            raise RuntimeError("database unavailable")

        def __exit__(self, *exc_info):
            return False

    monkeypatch.setattr(repository, "get_db", lambda: _Boom())

    with pytest.raises(RuntimeError):
        repository.save_command_history(_sample_response())


def test_create_tables_is_idempotent(temp_database):
    # Calling create_tables again on an existing schema must not raise.
    temp_database.create_tables()


def test_behavioral_memory_round_trip(temp_database):
    update_memory("open_calculator", "powershell", "calc.exe")

    context = get_memory_context()

    assert context is not None
    assert "open_calculator" in context["top_intents"]
    assert "calc.exe" in context["top_commands"]


def test_additive_migration_adds_audit_columns(tmp_path):
    """An older database missing the audit columns is upgraded in place."""
    from sqlalchemy import create_engine, inspect, text

    from synapsecli.database import connection

    db_path = tmp_path / "legacy.db"
    url = f"sqlite:///{db_path.as_posix()}"

    legacy_engine = create_engine(url)
    with legacy_engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE command_history ("
                "id INTEGER PRIMARY KEY, "
                "request_id VARCHAR UNIQUE NOT NULL, "
                "query TEXT NOT NULL, "
                "intent VARCHAR, action_type VARCHAR, shell_type VARCHAR, "
                "command TEXT, risk_level VARCHAR, status VARCHAR, "
                "execution_time_ms INTEGER, stdout TEXT, stderr TEXT, "
                "return_code INTEGER, created_at DATETIME)"
            )
        )
    legacy_engine.dispose()

    connection.configure_database(url)
    try:
        connection.create_tables()
        columns = {
            column["name"]
            for column in inspect(connection.get_engine()).get_columns("command_history")
        }
    finally:
        connection.reset_database()

    assert {"confirmation_required", "audit_json", "error_message"} <= columns
