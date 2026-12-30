"""Repository layer for database read/write operations.

The pipeline returns *nested* structured results (intent, policy, command,
validation, semantic, execution_policy, execution, trace).  The audit trail
flattens the queryable scalar fields into dedicated columns and stores the
full structured record as JSON so a run can be reconstructed after the fact.

Persistence failures are logged at ERROR level and re-raised so callers can
surface them instead of silently losing audit data.
"""

from __future__ import annotations

import json
import logging
import uuid
from typing import Any, Optional

from synapsecli.database.connection import get_db
from synapsecli.database.models import CommandHistory, PipelineTrace

logger = logging.getLogger(__name__)


def _as_dict(value: Any) -> dict:
    return value if isinstance(value, dict) else {}


def _first(*values: Any) -> Any:
    """Return the first value that is not None/empty-string."""
    for value in values:
        if value is not None and value != "":
            return value
    return None


def _json_dumps(value: Any) -> Optional[str]:
    if value is None:
        return None
    try:
        return json.dumps(value, default=str)
    except (TypeError, ValueError):
        return json.dumps(str(value))


def _normalize(response: dict) -> dict:
    """Extract flat + audit fields from a pipeline response.

    Handles both the nested pipeline shape and already-flat dictionaries so
    the repository remains usable from embedding applications.
    """
    intent = _as_dict(response.get("intent"))
    command = _as_dict(response.get("command"))
    execution = _as_dict(response.get("execution"))
    execution_policy = _as_dict(response.get("execution_policy"))
    policy = _as_dict(response.get("policy"))
    trace = _as_dict(response.get("trace"))

    command_text = command.get("command")
    if command_text is None and isinstance(response.get("command"), str):
        command_text = response.get("command")

    decision = policy.get("decision")
    confirmation_required = execution_policy.get("requires_confirmation")
    if confirmation_required is None:
        confirmation_required = decision == "REQUIRE_CONFIRMATION"

    audit = {
        key: response[key]
        for key in (
            "intent",
            "policy",
            "command",
            "validation",
            "semantic",
            "execution_policy",
            "execution",
            "trace",
        )
        if response.get(key) is not None
    }

    return {
        "request_id": response.get("request_id") or str(uuid.uuid4()),
        "query": response.get("query") or response.get("user_query") or "",
        "intent": _first(intent.get("intent"), response.get("intent_name")),
        "action_type": _first(intent.get("action_type"), response.get("action_type")),
        "shell_type": _first(
            command.get("shell_type"),
            intent.get("shell_type"),
            execution.get("shell_type"),
            response.get("shell_type"),
        ),
        "command": command_text,
        "risk_level": _first(
            command.get("expected_risk"),
            intent.get("risk_level"),
            execution_policy.get("risk_level"),
            response.get("risk_level"),
        ),
        "status": response.get("status"),
        "execution_time_ms": execution.get("execution_time_ms"),
        "stdout": execution.get("stdout"),
        "stderr": execution.get("stderr"),
        "return_code": execution.get("return_code"),
        "confirmation_required": bool(confirmation_required),
        "error_message": _first(
            execution.get("error_message"),
            response.get("reason"),
            response.get("message"),
        ),
        "audit_json": _json_dumps(audit) if audit else None,
        "trace_stages": trace.get("stages") or response.get("pipeline_stages") or [],
    }


def save_command_history(response: dict) -> str:
    """Persist a full pipeline response and its stage traces.

    Returns the ``request_id`` used for the record.

    Raises on failure (after logging) so audit loss is never silent.
    """
    fields = _normalize(response)
    request_id = fields.pop("request_id")
    trace_stages = fields.pop("trace_stages")

    try:
        with get_db() as session:
            session.add(CommandHistory(request_id=request_id, **fields))

            for idx, stage in enumerate(trace_stages or [], 1):
                session.add(
                    PipelineTrace(
                        request_id=request_id,
                        stage_name=stage.get("name")
                        or stage.get("stage_name")
                        or f"stage_{idx}",
                        stage_order=stage.get("stage_order") or idx,
                        latency_ms=stage.get("latency_ms"),
                        success=stage.get("success"),
                        error_message=stage.get("error_message"),
                    )
                )

            session.commit()
    except Exception:
        logger.exception(
            "Failed to persist command history for request_id=%s", request_id
        )
        raise

    return request_id


def get_recent_commands(limit: int = 10) -> list[dict]:
    """Return last N commands from CommandHistory (most recent first)."""
    with get_db() as session:
        records = (
            session.query(CommandHistory)
            .order_by(CommandHistory.created_at.desc())
            .limit(limit)
            .all()
        )
        return [record.to_dict() for record in records]


def get_command_by_request_id(request_id: str) -> Optional[dict]:
    """Lookup a single command by request_id."""
    with get_db() as session:
        record = (
            session.query(CommandHistory)
            .filter_by(request_id=request_id)
            .first()
        )
        return record.to_dict() if record else None
