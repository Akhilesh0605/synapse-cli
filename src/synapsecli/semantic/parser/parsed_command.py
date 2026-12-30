from enum import Enum
from pydantic import BaseModel, Field

class ShellType(str, Enum):
    BASH = "bash"
    ZSH = "zsh"
    POWERSHELL = "powershell"
    CMD = "cmd"
    UNKNOWN = "unknown"

class ParsedCommand(BaseModel):
    executable: str
    subcommand: str | None = None
    arguments: list[str] = Field(default_factory=list)
    flags: dict[str, str | bool] = Field(default_factory=dict)
    environment_variables: dict[str, str] = Field(default_factory=dict)
    shell_type: ShellType = ShellType.UNKNOWN
    raw_command: str = ""
    is_expression: bool = False
    property_access: str | None = None
    expression_text: str | None = None
    pipeline_commands: list[str] = Field(default_factory=list)
    redirections: list[str] = Field(default_factory=list)
    logical_operators: list[str] = Field(default_factory=list)
    powershell_provider: str | None = None
    powershell_path: str | None = None

    @property
    def command(self) -> str:
        if self.subcommand and self.subcommand.strip():
            return f"{self.executable} {self.subcommand}"
        return self.executable

    @property
    def primary_command(self) -> str:
        """
        Returns the primary command string (executable + subcommand if present).

        Examples:
            git status -> "git status"
            docker ps -> "docker ps"
            python -> "python"
        """
        if self.subcommand and self.subcommand.strip():
            return f"{self.executable} {self.subcommand}"
        return self.executable

    @property
    def command_path(self) -> tuple[str, ...]:
        """
        Returns the hierarchical command path after the executable.

        Examples:
            git status -> ("status",)
            git remote add origin -> ("remote", "add", "origin")
            docker ps -> ("ps",)
            docker container ls -> ("container", "ls")
            docker compose up -> ("compose", "up")
            npm install express -> ("install", "express")
            python script.py -> ("script.py",)

        Returns an empty tuple if neither subcommand nor arguments exist.
        """
        path = []
        if self.subcommand and self.subcommand.strip():
            path.append(self.subcommand)
        path.extend(self.arguments)
        return tuple(path)

    @property
    def has_pipeline(self) -> bool:
        return bool(self.pipeline_commands)

    @property
    def has_property_access(self) -> bool:
        """
        Returns True if command contains property access (e.g., PowerShell dot notation).
        """
        return self.property_access is not None

    @property
    def is_powershell(self) -> bool:
        return self.shell_type == ShellType.POWERSHELL


    @property
    def is_bash(self) -> bool:
        return self.shell_type == ShellType.BASH