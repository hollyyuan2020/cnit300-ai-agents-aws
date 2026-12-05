"""Run one Claude Code subagent (from .claude/agents/) headless, through the `claude` CLI.

Uses the Claude Code login already on this machine; no API key needed. Each call is
one non-interactive session (`claude -p --agent <name>`): the prompt goes in on stdin,
the result comes back as JSON. Edits are auto-accepted; other tools are limited to the
allow-list below, and anything else is denied (there is no one to answer a prompt).
"""
from __future__ import annotations

import json, os, pathlib, shutil, subprocess, sys
from dataclasses import dataclass, field

AGENT_BUDGET_USD = float(os.environ.get("AGENT_BUDGET_USD", "3"))     # cap per agent call
AGENT_TIMEOUT_S = int(os.environ.get("AGENT_TIMEOUT_S", "1800"))
ALLOWED_TOOLS = ["Read", "Grep", "Glob", "Edit", "Write"]
DISALLOWED_TOOLS = ["Bash(git *)", "PowerShell(git *)", "WebFetch", "WebSearch"]


def python_cmd(root: pathlib.Path) -> str:
    """The interpreter agents should use for pytest: this one (it has the lab dependencies),
    as a path relative to the repo when it lives there (e.g. .venv/Scripts/python.exe), so the
    command has no spaces and matches the permission rule. Forward slashes on Windows too:
    PowerShell accepts them, and a backslash in a permission rule is read as an escape."""
    exe = pathlib.Path(sys.executable)
    try:
        rel = exe.resolve().relative_to(pathlib.Path(root).resolve())
    except ValueError:
        return "python"
    return rel.as_posix() if os.name == "nt" else f"./{rel.as_posix()}"


def shell_rules(root: pathlib.Path) -> list[str]:
    """Agents may run pytest with the repo's interpreter, and nothing else in a shell."""
    py = python_cmd(root)
    return [f"Bash({py} -m pytest *)", f"PowerShell({py} -m pytest *)"]


@dataclass
class AgentRun:
    agent: str
    ok: bool
    summary: str
    cost_usd: float | None = None
    num_turns: int | None = None
    session_id: str | None = None
    permission_denials: list = field(default_factory=list)


class AgentRunnerError(Exception):
    """The runner itself could not start (as opposed to an agent run that went badly)."""


class ClaudeCLIRunner:
    def __init__(self, claude: str | None = None, budget_usd: float = AGENT_BUDGET_USD,
                 timeout_s: int = AGENT_TIMEOUT_S, run=subprocess.run):
        self.claude = claude or shutil.which("claude")
        self.budget_usd, self.timeout_s, self._run = budget_usd, timeout_s, run

    def command(self, agent: str, cwd: pathlib.Path) -> list[str]:
        if not self.claude:
            raise AgentRunnerError("the `claude` CLI was not found on PATH")
        return [self.claude, "-p", "--agent", agent,
                "--output-format", "json",
                "--permission-mode", "acceptEdits",
                "--allowedTools", *ALLOWED_TOOLS, *shell_rules(cwd),
                "--disallowedTools", *DISALLOWED_TOOLS,
                "--max-budget-usd", str(self.budget_usd),
                "--no-session-persistence"]

    def __call__(self, agent: str, prompt: str, cwd: pathlib.Path) -> AgentRun:
        try:
            proc = self._run(self.command(agent, cwd), input=prompt, cwd=cwd, capture_output=True,
                             text=True, encoding="utf-8", errors="replace", timeout=self.timeout_s)
        except subprocess.TimeoutExpired:
            return AgentRun(agent, False, f"agent timed out after {self.timeout_s}s")
        except FileNotFoundError as e:
            raise AgentRunnerError(f"could not start claude: {e}")
        try:
            out = json.loads(proc.stdout)
        except json.JSONDecodeError:
            tail = (proc.stdout + proc.stderr).strip()[-1500:]
            return AgentRun(agent, False, f"claude exited {proc.returncode} without JSON output: {tail}")
        return AgentRun(
            agent=agent,
            ok=proc.returncode == 0 and not out.get("is_error", False),
            summary=str(out.get("result") or out.get("subtype") or ""),
            cost_usd=out.get("total_cost_usd"),
            num_turns=out.get("num_turns"),
            session_id=out.get("session_id"),
            permission_denials=out.get("permission_denials") or [],
        )
