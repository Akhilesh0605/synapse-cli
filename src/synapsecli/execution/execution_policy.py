from typing import Optional

from synapsecli.schemas.execution_policy_schema import ExecutionMode, ExecutionPolicyResult

CAPABILITY_POLICIES = {
    "runtime.info": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 10,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "runtime.package": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 30,
        "allow_network": True,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "system.info": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 15,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "filesystem.read": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 10,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "filesystem.write": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 20,
        "allow_network": False,
        "allow_filesystem_write": True,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "network.read": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 30,
        "allow_network": True,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "network.write": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 45,
        "allow_network": True,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "process.read": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 10,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "process.write": {
        "execution_mode": ExecutionMode.SANDBOXED,
        "timeout_seconds": 60,
        "allow_network": False,
        "allow_filesystem_write": True,
        "allow_process_spawn": True,
        "sandbox_required": True,
    },
    "vcs.read": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 20,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "vcs.write": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 45,
        "allow_network": True,
        "allow_filesystem_write": True,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "container.read": {
        "execution_mode": ExecutionMode.RESTRICTED,
        "timeout_seconds": 30,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "container.write": {
        "execution_mode": ExecutionMode.SANDBOXED,
        "timeout_seconds": 60,
        "allow_network": True,
        "allow_filesystem_write": True,
        "allow_process_spawn": True,
        "sandbox_required": True,
    },
    "browser.launch": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 15,
        "allow_network": True,
        "allow_filesystem_write": False,
        "allow_process_spawn": True,
        "sandbox_required": False,
    },
    "browser.navigate": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 15,
        "allow_network": True,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "device.audio.read": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 10,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "device.audio.write": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 15,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "device.display.read": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 10,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "device.display.write": {
        "execution_mode": ExecutionMode.NORMAL,
        "timeout_seconds": 15,
        "allow_network": False,
        "allow_filesystem_write": False,
        "allow_process_spawn": False,
        "sandbox_required": False,
    },
    "application.launch": {
    "execution_mode": ExecutionMode.NORMAL,
    "timeout_seconds": 15,
    "allow_network": False,
    "allow_filesystem_write": False,
    "allow_process_spawn": True,
    "sandbox_required": False,
    },
}


class ExecutionPolicyEngine:
    """
    Deterministic execution governance engine.

    Responsibilities:
    - derive runtime policies
    - apply capability governance
    - apply risk governance
    - enforce execution contracts
    """

    @classmethod
    def derive_policy(
        cls,
        risk_level: str,
        capability: Optional[str] = None,
    ) -> ExecutionPolicyResult:

        normalized_risk = (risk_level or "LOW").upper()

        if not capability:
            return ExecutionPolicyResult(
                allowed=False,
                execution_mode=ExecutionMode.RESTRICTED,
                timeout_seconds=1,
                requires_confirmation=True,
                allow_network=False,
                allow_filesystem_write=False,
                allow_process_spawn=False,
                sandbox_required=False,
                dry_run=False,
                governance_reason="Capability classification missing.",
                risk_level=normalized_risk,
                capability=capability,
                policy_source="capability_policy",
            )

        config = CAPABILITY_POLICIES.get(capability)
        if not config:
            return ExecutionPolicyResult(
                allowed=False,
                execution_mode=ExecutionMode.RESTRICTED,
                timeout_seconds=1,
                requires_confirmation=True,
                allow_network=False,
                allow_filesystem_write=False,
                allow_process_spawn=False,
                sandbox_required=False,
                dry_run=False,
                governance_reason=f"Unknown capability: {capability}",
                risk_level=normalized_risk,
                capability=capability,
                policy_source="capability_policy",
            )

        execution_mode = config["execution_mode"]
        timeout_seconds = config["timeout_seconds"]
        requires_confirmation = False

        if normalized_risk == "LOW":
            pass
        elif normalized_risk == "MEDIUM":
            requires_confirmation = True
            timeout_seconds += 10
        elif normalized_risk == "HIGH":
            requires_confirmation = True
            timeout_seconds += 20
            if execution_mode != ExecutionMode.SANDBOXED:
                execution_mode = ExecutionMode.RESTRICTED
        else:
            return ExecutionPolicyResult(
                allowed=False,
                execution_mode=ExecutionMode.RESTRICTED,
                timeout_seconds=1,
                requires_confirmation=True,
                allow_network=False,
                allow_filesystem_write=False,
                allow_process_spawn=False,
                sandbox_required=False,
                dry_run=False,
                governance_reason=f"Unknown risk level: {risk_level}",
                risk_level=normalized_risk,
                capability=capability,
                policy_source="risk_policy",
            )

        return ExecutionPolicyResult(
            allowed=True,
            execution_mode=execution_mode,
            timeout_seconds=timeout_seconds,
            requires_confirmation=requires_confirmation,
            allow_network=config["allow_network"],
            allow_filesystem_write=config["allow_filesystem_write"],
            allow_process_spawn=config["allow_process_spawn"],
            sandbox_required=config["sandbox_required"],
            dry_run=execution_mode == ExecutionMode.DRY_RUN,
            governance_reason=None,
            risk_level=normalized_risk,
            capability=capability,
            policy_source="capability_policy",
        )