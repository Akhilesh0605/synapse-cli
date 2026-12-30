import time
import logging
import json
import os
import re
import webbrowser
import uuid
from typing import Optional
from datetime import datetime,timezone

from synapsecli.llm.client import generate_command, generate_ai_response
from synapsecli.llm.shell_generator import generate_shell_command
from synapsecli.validator.command_validator import CommandValidator
from synapsecli.risk.policy_engine import PolicyEngine, PolicyDecision, PolicyResult
from synapsecli.utils.os_detect import detect_os_context
from synapsecli.schemas.intent_schema import IntentSchema
from synapsecli.schemas.command_schema import ShellCommandSchema
from synapsecli.schemas.execution_policy_schema import ExecutionPolicyResult
from synapsecli.schemas.runtime_trace_schema import RuntimeStageTrace
from synapsecli.schemas.execution_schema import ExecutionResult
from synapsecli.execution.executor import CommandExecutor
from synapsecli.execution.sandbox import SandboxExecutor
from synapsecli.utils.find_executable import find_executable
from synapsecli.semantic.semantic_validator import SemanticValidator
from synapsecli.semantic.analyzer_registry import build_default_registry
from synapsecli.execution.execution_policy import ExecutionPolicyEngine
from synapsecli.utils.windows_volume import apply_windows_volume_intent
from synapsecli.utils.windows_brightness import apply_windows_brightness_intent
from synapsecli.database.repository import save_command_history
from synapsecli.database.memory import update_memory, get_memory_context

logger = logging.getLogger(__name__)

semantic_validator = SemanticValidator(build_default_registry())



def make_trace(
    stage_name:      str,
    stage_order:     int,
    start:           float,
    success:         bool,
    error_message:   Optional[str]   = None,
    input_snapshot:  Optional[dict]  = None,
    output_snapshot: Optional[dict]  = None,
) -> RuntimeStageTrace:
    end = time.time()
    return RuntimeStageTrace(
        stage_name      = stage_name,
        stage_order     = stage_order,
        started_at      = start,
        completed_at    = end,
        started_at_utc   = datetime.fromtimestamp(start, tz=timezone.utc).isoformat(),
        completed_at_utc = datetime.fromtimestamp(end,   tz=timezone.utc).isoformat(),
        latency_ms      = int((end - start) * 1000),
        success         = success,
        error_message   = error_message,
        input_snapshot  = input_snapshot,
        output_snapshot = output_snapshot,
    )

import getpass

# ------ Deterministic Retry Classifier ------

_NON_RETRYABLE_PHRASES = (
    "no such file",
    "file not found",
    "path not found",
    "no such container",
    "container not found",
    "image not found",
    "repository not found",
    "branch not found",
    "host not found",
    "could not resolve host",
    "dns",
    "authentication failed",
    "access denied",
    "object does not exist",
)

_RETRYABLE_PHRASES = (
    "is not recognized as an internal or external command",
    "command not found",
    "executable not found",
    "pip not found",
    "invalid flag",
    "unsupported option",
    "unrecognized argument",
    "permission denied",
    "administrator",
    "root required",
    "execution policy",
)


def classify_execution_failure(stderr: str, exit_code: int) -> dict:
    """
    Deterministic classifier for execution failures.
    
    Decides whether a failure should be sent to Retry LLM or failed immediately.
    
    Args:
        stderr: Error output from failed command execution.
        exit_code: Process exit code (accepted for tracing only, not used for classification).
    
    Returns:
        dict with keys:
            - retryable (bool): Whether failure can be fixed by LLM retry.
            - reason (str): Classification reason.
    """
    if not stderr:
        return {"retryable": False, "reason": "empty stderr"}
    
    stderr_lower = stderr.lower()
    
    # Check non-retryable phrases first (order matters).
    for phrase in _NON_RETRYABLE_PHRASES:
        if phrase in stderr_lower:
            return {
                "retryable": False,
                "reason": f"non-retryable: {phrase}",
            }
    
    # Check retryable phrases.
    for phrase in _RETRYABLE_PHRASES:
        if phrase in stderr_lower:
            return {
                "retryable": True,
                "reason": f"retryable: {phrase}",
            }
    
    # Default: fail-safe to non-retryable.
    return {
        "retryable": False,
        "reason": "unrecognized execution failure",
    }


runtime_context = {
    "os":       detect_os_context(),
    "username": getpass.getuser(),
    "home":     os.path.expanduser("~"),
    "desktop":  os.path.join(os.path.expanduser("~"), "Desktop"),
}


# =============================================================================
# Confirmation artifact reuse helpers
#
# The confirmation gate runs only after a concrete artifact exists, so the
# exact CommandValidator/SemanticValidator/ExecutionPolicy-validated command
# can be carried forward and executed without re-running the intent or shell
# synthesis LLMs.
# =============================================================================

def _restore_traces(stages: Optional[list]) -> list:
    """Rebuild RuntimeStageTrace objects from a persisted response."""
    restored = []
    for stage in stages or []:
        try:
            restored.append(RuntimeStageTrace(**stage))
        except Exception as exc:  # pragma: no cover - defensive
            logger.debug("Could not restore trace stage %r: %s", stage, exc)
    return restored


def _execute_volume_intent(intent_result, policy_result, traces, user_query) -> dict:
    start = time.time()
    percent = int(intent_result.parameters.get("percent", 1) or 1)
    volume_result = apply_windows_volume_intent(intent_result.intent, percent)

    execution_result = ExecutionResult(
        request_id=str(uuid.uuid4()),
        success=volume_result.success,
        stdout=volume_result.message if volume_result.success else "",
        stderr="" if volume_result.success else volume_result.message,
        return_code=0 if volume_result.success else 1,
        execution_time_ms=int((time.time() - start) * 1000),
        timed_out=False,
        killed=False,
        command=f"{intent_result.intent}:{percent}",
        shell_type=intent_result.shell_type,
        retry_attempt=0,
        started_at=datetime.now(),
        completed_at=datetime.now(),
        error_message=None if volume_result.success else volume_result.message,
    )

    traces.append(make_trace(
        stage_name="execution",
        stage_order=3,
        start=start,
        success=execution_result.success,
        error_message=execution_result.error_message,
        input_snapshot=intent_result.model_dump(mode="json"),
        output_snapshot=execution_result.model_dump(mode="json"),
    ))

    final_status = "success" if execution_result.success else "execution_failed"
    return _response(
        final_status,
        traces,
        intent=intent_result,
        policy=policy_result,
        execution=execution_result,
        query=user_query,
    )


def _execute_brightness_intent(intent_result, policy_result, traces, user_query) -> dict:
    start = time.time()
    level = int(intent_result.parameters.get("level", 1) or 1)
    brightness_result = apply_windows_brightness_intent(intent_result.intent, level)

    execution_result = ExecutionResult(
        request_id=str(uuid.uuid4()),
        success=brightness_result.success,
        stdout=brightness_result.message if brightness_result.success else "",
        stderr="" if brightness_result.success else brightness_result.message,
        return_code=0 if brightness_result.success else 1,
        execution_time_ms=int((time.time() - start) * 1000),
        timed_out=False,
        killed=False,
        command=f"{intent_result.intent}:{level}",
        shell_type=intent_result.shell_type,
        retry_attempt=0,
        started_at=datetime.now(),
        completed_at=datetime.now(),
        error_message=None if brightness_result.success else brightness_result.message,
    )

    traces.append(make_trace(
        stage_name="execution",
        stage_order=3,
        start=start,
        success=execution_result.success,
        error_message=execution_result.error_message,
        input_snapshot=intent_result.model_dump(mode="json"),
        output_snapshot=execution_result.model_dump(mode="json"),
    ))

    final_status = "success" if execution_result.success else "execution_failed"
    return _response(
        final_status,
        traces,
        intent=intent_result,
        policy=policy_result,
        execution=execution_result,
        query=user_query,
    )


def _respond_ai(intent_result, policy_result, traces, user_query) -> dict:
    if intent_result.query_type == "realtime_data":
        query = intent_result.parameters.get("topic", user_query)
        webbrowser.open(f"https://www.google.com/search?q={query}")
        return _response(
            "web_search",
            traces,
            intent=intent_result,
            message=f"Opened search for: {query}",
            query=user_query,
        )

    if intent_result.query_type == "static_knowledge":
        answer = generate_ai_response(user_query)
        return _response(
            "ai_response",
            traces,
            intent=intent_result,
            answer=answer,
        )

    return _response(
        "ai_response",
        traces,
        intent=intent_result,
        policy=policy_result,
        query=user_query,
    )


def _respond_web_navigation(intent_result, policy_result, traces, user_query) -> dict:
    url = intent_result.parameters.get("url")

    if url and "watch?v=" in url:
        search_query = intent_result.parameters.get("search_query", user_query)
        url = f"https://www.youtube.com/results?search_query={search_query.replace(' ', '+')}"

    elif not url:
        url = f"https://www.google.com/search?q={user_query.replace(' ', '+')}"

    return _response(
        "web_navigation",
        traces,
        intent=intent_result,
        policy=policy_result,
        url=url,
        query=user_query,
    )


def _require_confirmation(traces, *, intent_result, policy_result, user_query,
                          command_result=None, execution_policy_result=None,
                          kind, reason) -> dict:
    return _response(
        "require_confirmation",
        traces,
        reason=reason,
        intent=intent_result,
        policy=policy_result,
        command=command_result,
        execution_policy=execution_policy_result,
        pending={"kind": kind},
        query=user_query,
    )


def _validate_and_execute(
    intent_result,
    policy_result,
    command_result,
    traces,
    user_query,
    *,
    confirmation_satisfied: bool,
    policy_requires_confirmation: bool = False,
    record_validation_traces: bool = True,
) -> dict:
    """Validate a synthesized command and execute it.

    Static validation, semantic validation, and execution-policy checks are
    always applied here.  If confirmation is required and not already
    satisfied, execution stops and the exact artifact is returned with a
    ``pending`` descriptor so it can be resumed without any LLM call.

    This routine is shared by the live pipeline and by
    :func:`execute_confirmed`; in the latter case validation is re-run as a
    safety gate but the original validation traces are preserved.
    """

    attempt = command_result.retry_attempt
    execution_result = None
    execution_policy_result = None

    while True:
        start      = time.time()
        validation = CommandValidator.validate(command_result)

        if record_validation_traces:
            traces.append(make_trace(
                stage_name      = "command_validation",
                stage_order     = 4,
                start           = start,
                success         = validation.safe,
                error_message   = (
                    "; ".join(v.reason for v in validation.violations)
                    if not validation.safe else None
                ),
                input_snapshot  = command_result.model_dump(mode="json"),
                output_snapshot = validation.model_dump(mode="json"),
            ))

        if not validation.safe:
            return _response("blocked", traces, reason="Command failed static validation.",
                             intent=intent_result, policy=policy_result,
                             command=command_result, violations=validation.violations,
                             query=user_query)

        start = time.time()

        semantic_result = semantic_validator.validate(
            intent_result,
            command_result,
        )

        if record_validation_traces:
            traces.append(make_trace(
                stage_name="semantic_validation",
                stage_order=5,
                start=start,
                success=semantic_result.safe,
                error_message=(
                        "; ".join(v.reason for v in semantic_result.violations)
                        if not semantic_result.safe else None
                    ),
                input_snapshot=command_result.model_dump(mode="json"),
                output_snapshot=semantic_result.model_dump(mode="json"),
            ))

        if not semantic_result.safe:
            return _response(
                "blocked",
                traces,
                reason="Semantic validation failed.",
                intent=intent_result,
                policy=policy_result,
                command=command_result,
                semantic=semantic_result,
                query=user_query,
            )

        start=time.time()
        execution_policy_result = (
        ExecutionPolicyEngine.derive_policy(
            risk_level=command_result.expected_risk,
            capability=semantic_result.capability,
        )
        )
        if record_validation_traces:
            traces.append(make_trace(
                stage_name="execution_policy",
                stage_order=6,
                start=start,
                success=execution_policy_result.allowed,
                error_message=None if execution_policy_result.allowed else execution_policy_result.governance_reason,
                input_snapshot={
                    "risk_level": command_result.expected_risk,
                    "capability": semantic_result.capability,
                },
                output_snapshot=execution_policy_result.model_dump(),
            ))

        if not execution_policy_result.allowed:
            return _response(
                "blocked",
                traces,
                reason=execution_policy_result.governance_reason,
                intent=intent_result,
                policy=policy_result,
                command=command_result,
                execution_policy=execution_policy_result,
                query=user_query,
            )

        # A confirmation requirement (from the policy engine or the execution
        # policy) stops execution until the exact artifact is approved.  The
        # artifact is returned so approval can execute it unchanged.
        if (
            policy_requires_confirmation
            or execution_policy_result.requires_confirmation
        ) and not confirmation_satisfied:
            if policy_requires_confirmation:
                reason = policy_result.reason
            else:
                reason = (
                    "Execution policy requires confirmation before running "
                    f"this command (risk={execution_policy_result.risk_level}, "
                    f"mode={execution_policy_result.execution_mode.value})."
                )
            return _require_confirmation(
                traces,
                intent_result=intent_result,
                policy_result=policy_result,
                user_query=user_query,
                command_result=command_result,
                execution_policy_result=execution_policy_result,
                kind="command",
                reason=reason,
            )

        # --- Username substitution for cross-platform compatibility ---
        username = os.environ.get("USERNAME") or os.environ.get("USER")
        if username:
            if hasattr(command_result, "command") and isinstance(command_result.command, str):
                command_result.command = (
                    command_result.command
                    .replace("{username}", username)
                    .replace("$USER", username)
                    .replace("$USERNAME", username)
                )
            if hasattr(command_result, "parameters") and isinstance(command_result.parameters, dict):
                for k, v in command_result.parameters.items():
                    if isinstance(v, str):
                        command_result.parameters[k] = (
                            v.replace("{username}", username)
                             .replace("$USER", username)
                             .replace("$USERNAME", username)
                        )

        # --- Dynamic executable path resolution for all system/app launches ---
        # Only attempt for commands that look like app launches (start, start-process, open, explorer, etc.)
        if hasattr(command_result, "command") and isinstance(command_result.command, str):
            cmd = command_result.command.strip()
            # Regex for launch patterns: e.g., start app, start 'C:\\Path\\App.exe', start-process -FilePath 'app', open app, explorer app
            launch_patterns = [
                r"^(start|open|explorer)\\s+['\"]?([^'\"]+)['\"]?",
                r"start-process\\s+-filepath\\s+['\"]?([^'\"]+)['\"]?",
            ]
            for pat in launch_patterns:
                m = re.search(pat, cmd, re.IGNORECASE)
                if m:
                    if pat.startswith("^(start"):
                        app_token = m.group(2)
                    else:
                        app_token = m.group(1)

                    # If a full path was provided but it doesn't exist, try resolving by basename
                    app_token_expanded = os.path.expandvars(os.path.expanduser(app_token))
                    if os.path.isabs(app_token_expanded) and not os.path.isfile(app_token_expanded):
                        app_base = os.path.splitext(os.path.basename(app_token_expanded))[0]
                    else:
                        app_base = os.path.splitext(os.path.basename(app_token_expanded))[0]

                    exe_path = find_executable(app_base)
                    if exe_path:
                        if pat.startswith("^(start"):
                            command_result.command = re.sub(pat, f"{m.group(1)} \"{exe_path}\"", cmd, flags=re.IGNORECASE)
                        else:
                            command_result.command = re.sub(r"-filepath\\s+['\"]?([^'\"]+)['\"]?", f"-FilePath '{exe_path}'", cmd, flags=re.IGNORECASE)
                    break

        start=time.time()
        if execution_policy_result.sandbox_required:
            execution_result = SandboxExecutor.execute(command_result, execution_policy_result)
        else:
            execution_result = CommandExecutor.execute(command_result, execution_policy_result)

        traces.append(make_trace(
                stage_name      = "execution",
                stage_order     = 7,
                start           = start,
                success         = execution_result.success,
                error_message   = execution_result.error_message,
                input_snapshot  = command_result.model_dump(mode="json"),
                output_snapshot = execution_result.model_dump(mode="json"),
            ))

        if execution_result.success:
            break

        if attempt >= 2:
            break

        # ---- Deterministic retry classification ----
        retry_classification = classify_execution_failure(
            execution_result.stderr,
            execution_result.return_code,
        )
        
        traces.append(make_trace(
            stage_name      = "retry_classification",
            stage_order     = 8,
            start           = time.time(),
            success         = retry_classification["retryable"],
            error_message   = retry_classification["reason"],
            input_snapshot  = {
                "stderr": execution_result.stderr,
                "exit_code": execution_result.return_code,
            },
            output_snapshot = retry_classification,
        ))
        
        if not retry_classification["retryable"]:
            # Non-retryable failure: skip Retry LLM, return error immediately.
            break

        attempt += 1
        retry_start = time.time()
        retry_command = generate_shell_command(
            intent_result,
            retry_attempt=attempt,
            stderr=execution_result.stderr,
            exit_code=execution_result.return_code,
        )
        traces.append(make_trace(
            stage_name      = "shell_generation",
            stage_order     = 3,
            start           = retry_start,
            success         = retry_command is not None,
            error_message   = None if retry_command else "LLM #2 returned None",
            input_snapshot  = intent_result.model_dump(mode="json"),
            output_snapshot = retry_command.model_dump(mode="json") if retry_command else None,
        ))
        if retry_command is None:
            return _response("error", traces, message="Failed to generate shell command.",
                             intent=intent_result, query=user_query)
        command_result = retry_command
        

    logger.info(
        "Pipeline complete | stages: %d | total_ms: %d",
        len(traces),
        sum(t.latency_ms for t in traces),
    )

    final_status = (
    "success"
    if execution_result.success
    else "execution_failed"
    )

    return _response(
    final_status,
    traces,
    intent=intent_result,
    policy=policy_result,
    execution_policy=execution_policy_result,
    command=command_result,
    execution=execution_result,
    query=user_query,
    )



def process_query(user_query: str, force_confirm: bool = False) -> dict:

    traces = []   # collect all stage traces
    
    # Inject behavioral memory context into runtime query
    try:
        memory_context = get_memory_context()
        if memory_context:
            enriched_query = f"[MEMORY: {json.dumps(memory_context)}]\n{user_query}"
        else:
            enriched_query = user_query
    except Exception as e:
        logger.debug(f"Memory context injection failed: {str(e)}")
        enriched_query = user_query

    start         = time.time()
    intent_result = generate_command(enriched_query)

    traces.append(make_trace(
        stage_name      = "intent_generation",
        stage_order     = 1,
        start           = start,
        success         = intent_result is not None,
        error_message   = None if intent_result else "LLM #1 returned None",
        input_snapshot  = {"query": user_query},
        output_snapshot = intent_result.model_dump() if intent_result else None,
    ))

    if intent_result is None:
        return _response("error", traces, message="Failed to generate intent schema.", query=user_query)

    start         = time.time()
    engine        = PolicyEngine(os_context=detect_os_context())
    policy_result = engine.evaluate(intent_result)

    traces.append(make_trace(
        stage_name      = "policy_evaluation",
        stage_order     = 2,
        start           = start,
        success         = True,   # engine always returns a result
        input_snapshot  = intent_result.model_dump(mode="json"),
        output_snapshot = policy_result.model_dump(mode="json"),
    ))

    if policy_result.decision == PolicyDecision.BLOCK:
        return _response("blocked", traces, reason=policy_result.reason,
                         intent=intent_result, policy=policy_result, query=user_query)

    if policy_result.decision == PolicyDecision.CLARIFY:
        return _response("clarify", traces, reason=policy_result.reason,
                         intent=intent_result, policy=policy_result, query=user_query)

    # A policy-level REQUIRE_CONFIRMATION no longer short-circuits before the
    # command is synthesized.  The requirement is carried forward and enforced
    # once a concrete, validated artifact exists, so the user approves exactly
    # what will run (see _validate_and_execute / execute_confirmed).
    policy_requires_confirmation = (
        policy_result.decision == PolicyDecision.REQUIRE_CONFIRMATION
    )

    if intent_result.action_type == "ai_response":
        if policy_requires_confirmation and not force_confirm:
            return _require_confirmation(
                traces,
                intent_result=intent_result,
                policy_result=policy_result,
                user_query=user_query,
                kind="ai_response",
                reason=policy_result.reason,
            )
        return _respond_ai(intent_result, policy_result, traces, user_query)

    if intent_result.action_type == "web_navigation":
        if policy_requires_confirmation and not force_confirm:
            return _require_confirmation(
                traces,
                intent_result=intent_result,
                policy_result=policy_result,
                user_query=user_query,
                kind="web_navigation",
                reason=policy_result.reason,
            )
        return _respond_web_navigation(intent_result, policy_result, traces, user_query)

    volume_intents = {
        "increase_volume",
        "decrease_volume",
        "set_volume",
        "adjust_volume",
        "mute_volume",
    }
    if intent_result.intent in volume_intents:
        if detect_os_context() != "windows":
            return _response(
                "blocked",
                traces,
                reason="Volume control is only implemented for Windows in this build.",
                intent=intent_result,
                policy=policy_result,
                query=user_query,
            )

        if policy_requires_confirmation and not force_confirm:
            return _require_confirmation(
                traces,
                intent_result=intent_result,
                policy_result=policy_result,
                user_query=user_query,
                kind="device_volume",
                reason=policy_result.reason,
            )
        return _execute_volume_intent(intent_result, policy_result, traces, user_query)

    brightness_intents = {
        "increase_screen_brightness",
        "decrease_screen_brightness",
        "set_screen_brightness",
        "adjust_screen_brightness",
    }
    if intent_result.intent in brightness_intents:
        if detect_os_context() != "windows":
            return _response(
                "blocked",
                traces,
                reason="Screen brightness control is only implemented for Windows in this build.",
                intent=intent_result,
                policy=policy_result,
                query=user_query,
            )

        if policy_requires_confirmation and not force_confirm:
            return _require_confirmation(
                traces,
                intent_result=intent_result,
                policy_result=policy_result,
                user_query=user_query,
                kind="device_brightness",
                reason=policy_result.reason,
            )
        return _execute_brightness_intent(intent_result, policy_result, traces, user_query)


    start          = time.time()
    command_result = generate_shell_command(intent_result)

    traces.append(make_trace(
        stage_name      = "shell_generation",
        stage_order     = 3,
        start           = start,
        success         = command_result is not None,
        error_message   = None if command_result else "LLM #2 returned None",
        input_snapshot  = intent_result.model_dump(mode="json"),
        output_snapshot = command_result.model_dump(mode="json") if command_result else None,
    ))

    if command_result is None:
        return _response("error", traces, message="Failed to generate shell command.",
                         intent=intent_result, query=user_query)

    return _validate_and_execute(
        intent_result,
        policy_result,
        command_result,
        traces,
        user_query,
        confirmation_satisfied=force_confirm,
        policy_requires_confirmation=policy_requires_confirmation,
        record_validation_traces=True,
    )



def _response(status: str, traces: list, **kwargs) -> dict:

    # serialize any pydantic models in kwargs
    serialized = {}
    for key, value in kwargs.items():
        if hasattr(value, "model_dump"):
            serialized[key] = value.model_dump(mode="json")
        elif isinstance(value, list):
            serialized[key] = [
                v.model_dump(mode="json") if hasattr(v, "model_dump") else v
                for v in value
            ]
        else:
            serialized[key] = value

    response = {
        "status": status,
        "trace": {
            "stages":       [t.model_dump(mode="json") for t in traces],
            "total_ms":     sum(t.latency_ms for t in traces),
            "stages_run":   len(traces),
            "failed_stage": next(
                (t.stage_name for t in traces if not t.success), None
            ),
        },
       **serialized,
    }

    execution_policy = serialized.get("execution_policy")
    policy = serialized.get("policy")
    active_policy = execution_policy if isinstance(execution_policy, dict) else policy
    if isinstance(active_policy, dict) and active_policy.get("execution_mode"):
        response["trace"]["execution_mode"] = active_policy.get("execution_mode")
        response["trace"]["sandbox_required"] = bool(active_policy.get("sandbox_required"))

    if "execution" in serialized and isinstance(serialized["execution"], dict):
        response.setdefault("request_id", serialized["execution"].get("request_id"))

    if not response.get("request_id"):
        response["request_id"] = serialized.get("request_id") or str(uuid.uuid4())
    if not response.get("query"):
        response["query"] = kwargs.get("query", "")
    
    # --- Audit trail -----------------------------------------------------
    # Persistence is part of the package contract.  Failures are logged and
    # surfaced on the response instead of being silently swallowed.
    response["audit_persistence"] = {"persisted": False, "error": None}
    try:
        save_command_history({
            **response,
            "pipeline_stages": response["trace"]["stages"],
        })
        response["audit_persistence"]["persisted"] = True
    except Exception as e:
        response["audit_persistence"]["error"] = str(e)
        logger.error("Audit persistence failed: %s", e)

    # --- Behavioral memory (independent of audit persistence) ------------
    if status == "success" and "execution" in serialized:
        try:
            execution = serialized.get("execution", {})
            intent = serialized.get("intent", {})
            command = serialized.get("command", {})

            if intent.get("intent") and command.get("command"):
                update_memory(
                    intent=intent.get("intent"),
                    shell_type=intent.get("shell_type", "unknown"),
                    command=command.get("command"),
                )
        except Exception as e:
            logger.warning("Behavioral memory update failed: %s", e)

    return response


def execute_confirmed(pending_response: dict) -> dict:
    """Execute the exact validated artifact the user approved.

    This is the confirmation-resume path.  It performs **no** intent or shell
    synthesis LLM calls.  The carried ``ShellCommandSchema`` is re-validated
    (static, semantic, execution policy) as a safety gate and then executed
    with the existing retry loop.

    ``pending_response`` is a ``require_confirmation`` response produced by
    :func:`process_query`.
    """

    pending = pending_response.get("pending") or {}
    kind = pending.get("kind", "command")
    user_query = pending_response.get("query", "")
    traces = _restore_traces(pending_response.get("trace", {}).get("stages", []))

    try:
        intent_result = IntentSchema(**(pending_response.get("intent") or {}))
        policy_result = PolicyResult(**(pending_response.get("policy") or {}))
    except Exception as exc:
        return _response("error", traces,
                         message=f"Invalid pending confirmation: {exc}",
                         query=user_query)

    if kind == "command":
        command_payload = pending_response.get("command")
        if not command_payload:
            return _response("error", traces,
                             message="Pending confirmation has no command artifact.",
                             query=user_query)
        command_result = ShellCommandSchema(**command_payload)
        return _validate_and_execute(
            intent_result,
            policy_result,
            command_result,
            traces,
            user_query,
            confirmation_satisfied=True,
            policy_requires_confirmation=False,
            record_validation_traces=False,
        )

    if kind == "device_volume":
        return _execute_volume_intent(intent_result, policy_result, traces, user_query)

    if kind == "device_brightness":
        return _execute_brightness_intent(intent_result, policy_result, traces, user_query)

    if kind == "ai_response":
        return _respond_ai(intent_result, policy_result, traces, user_query)

    if kind == "web_navigation":
        return _respond_web_navigation(intent_result, policy_result, traces, user_query)

    return _response("error", traces,
                     message=f"Unknown pending confirmation kind: {kind}",
                     query=user_query)
