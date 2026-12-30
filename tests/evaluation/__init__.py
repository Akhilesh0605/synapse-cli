"""SynapseCLI evaluation harness (hermetic, deterministic).

This package never calls a real LLM, never executes a real shell command, and
never touches the network.  It monkeypatches the pipeline's external
boundaries at runtime and evaluates the *decisions* the real
policy/validation/orchestration layers make.
"""
