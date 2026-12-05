"""Offline tests for develop_module and the claude CLI runner.

Each test builds a throwaway git repo (validation/, schema/, rubrics/, one module) so the
real gates run but nothing touches this repo. Fake runners stand in for the subagents.
"""
import json, pathlib, shutil, subprocess
from types import SimpleNamespace as NS

import pytest

from orchestrator import orchestrator as orch
from orchestrator.agents import AgentRun, ClaudeCLIRunner, python_cmd
from orchestrator.test_rubric_eval import FakeClient, _result
from testkit import FIX                                    # sample modules (fixtures/)

ROOT = pathlib.Path(__file__).resolve().parents[1]
MOD = "cnit381-w2-docker"
BREAK = "\nraise RuntimeError('broken for the test')\n"


def _git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True, text=True).stdout


@pytest.fixture
def repo(tmp_path):
    r = tmp_path / "repo"
    ign = shutil.ignore_patterns("__pycache__", "rubric-eval.json")
    for d in ("validation", "schema", "rubrics"):
        shutil.copytree(ROOT / d, r / d, ignore=ign)
    shutil.copytree(FIX / "modules" / MOD, r / "modules" / MOD, ignore=ign)
    shutil.copy(ROOT / ".gitignore", r / ".gitignore")
    _git(r, "init", "-q", "-b", "main")
    _git(r, "config", "user.email", "test@example.invalid")
    _git(r, "config", "user.name", "Test")
    _git(r, "add", "-A")
    _git(r, "commit", "-q", "-m", "init")
    return r


def _break_lab(repo):
    app = repo / "modules" / MOD / "labs" / "app.py"
    app.write_text(app.read_text(encoding="utf-8") + BREAK, encoding="utf-8")
    _git(repo, "commit", "-qam", "break the lab")


class FakeRunner:
    """Records calls; `action(agent, prompt, root)` edits files like an agent would."""
    def __init__(self, action=lambda *a: None, ok=True):
        self.calls, self.action, self.ok = [], action, ok

    def __call__(self, agent, prompt, cwd):
        self.calls.append((agent, prompt))
        self.action(agent, prompt, pathlib.Path(cwd))
        return AgentRun(agent, self.ok, f"{agent} did its part", cost_usd=0.5, num_turns=3)


def _fix_lab(agent, prompt, root):
    app = root / "modules" / MOD / "labs" / "app.py"
    app.write_text(app.read_text(encoding="utf-8").replace(BREAK, ""), encoding="utf-8")


def _module(repo):
    return repo / "modules" / MOD


def test_already_passing_runs_no_agent_and_leaves_no_branch(repo):
    runner = FakeRunner()
    r = orch.develop_module(_module(repo), runner=runner, rubric=False)
    assert r["status"] == "already_passing" and r["branch"] is None
    assert runner.calls == []
    assert _git(repo, "branch", "--show-current").strip() == "main"
    assert "-rev-" not in _git(repo, "branch")


def test_failing_lab_is_repaired_by_lab_engineer_and_committed(repo):
    _break_lab(repo)
    runner = FakeRunner(_fix_lab)
    r = orch.develop_module(_module(repo), runner=runner, rubric=True,
                            client=FakeClient(_result([4, 4, 4, 4, 4])))
    assert r["status"] == "ready_for_pr", r
    assert r["revisions"] == 1 and [c[0] for c in runner.calls] == ["lab-engineer"]
    prompt = runner.calls[0][1]
    assert "broken for the test" in prompt                  # the failing output reached the agent
    assert "Edit only files inside modules/cnit381-w2-docker/" in prompt
    assert f"-m pytest modules/{MOD}/tests -q" in prompt
    assert _git(repo, "branch", "--show-current").strip() == r["branch"]
    assert r["branch"].startswith(f"module/{MOD}-rev-")
    files = _git(repo, "show", "--name-only", "--format=", "HEAD").split()
    assert f"modules/{MOD}/labs/app.py" in files
    assert all(f.startswith(f"modules/{MOD}/") for f in files)
    assert _git(repo, "status", "--porcelain").strip() == ""
    body = pathlib.Path(r["pr_body_file"]).read_text(encoding="utf-8")
    assert "| lab_tests | passed |" in body and "lab-engineer" in body
    assert "> lab-engineer did its part" in body                 # full summary, quoted
    assert r["cost_usd"] == 0.5


def test_gives_up_after_max_revisions_and_escalates(repo):
    _break_lab(repo)
    runner = FakeRunner()                                   # never fixes anything
    r = orch.develop_module(_module(repo), runner=runner, rubric=False, max_revisions=2)
    assert r["status"] == "escalated" and r["revisions"] == 2
    assert len(runner.calls) == 2
    assert "MAX_REVISIONS=2" in r["reason"]
    esc = pathlib.Path(r["escalation_file"]).read_text(encoding="utf-8")
    assert "lab_tests" in esc and "broken for the test" in esc
    assert _git(repo, "log", "-1", "--format=%s").strip() == "break the lab"   # nothing committed


def test_agent_editing_outside_the_module_stops_immediately(repo):
    _break_lab(repo)
    def stray(agent, prompt, root):
        (root / "schema" / "module.schema.json").write_text("{}", encoding="utf-8")
    runner = FakeRunner(stray)
    r = orch.develop_module(_module(repo), runner=runner, rubric=False, max_revisions=2)
    assert r["status"] == "escalated" and len(runner.calls) == 1
    assert "schema/module.schema.json" in r["reason"]
    assert _git(repo, "log", "-1", "--format=%s").strip() == "break the lab"


def test_task_runs_first_with_the_chosen_agent(repo):
    def edit(agent, prompt, root):
        c = root / "modules" / MOD / "content.md"
        c.write_text(c.read_text(encoding="utf-8") + "\nOne more sentence.\n", encoding="utf-8")
    runner = FakeRunner(edit)
    r = orch.develop_module(_module(repo), runner=runner, rubric=False,
                            task="Add one sentence.", task_agent="content-developer")
    assert r["status"] == "ready_for_pr" and r["revisions"] == 0
    assert runner.calls[0][0] == "content-developer" and "Task: Add one sentence." in runner.calls[0][1]
    assert "One more sentence." in _git(repo, "show", "HEAD")
    assert "skipped" in pathlib.Path(r["pr_body_file"]).read_text(encoding="utf-8")


def test_low_rubric_score_goes_to_content_developer_with_the_fix(repo):
    client = FakeClient(_result([4, 1, 4, 4, 4]))           # stays failing
    runner = FakeRunner()
    r = orch.develop_module(_module(repo), runner=runner, rubric=True, client=client, max_revisions=1)
    assert r["status"] == "escalated"
    agent, prompt = runner.calls[0]
    assert agent == "content-developer" and "Fix: do this" in prompt and "score 1 (needs" in prompt


def test_refuses_to_start_on_a_dirty_tree(repo):
    (repo / "validation" / "conftest.py").write_text("# edited\n", encoding="utf-8")
    with pytest.raises(orch.OrchestratorError, match="clean"):
        orch.develop_module(_module(repo), runner=FakeRunner(), rubric=False)


def test_no_commit_leaves_changes_and_branch_alone(repo):
    _break_lab(repo)
    r = orch.develop_module(_module(repo), runner=FakeRunner(_fix_lab), rubric=False, commit=False)
    assert r["status"] == "ready_for_pr" and "commit" not in r and r["branch"] is None
    assert _git(repo, "branch", "--show-current").strip() == "main"
    assert f"modules/{MOD}/labs/app.py" in _git(repo, "status", "--porcelain")


# ---------------- the claude CLI runner ----------------
def test_cli_runner_command_and_result_parsing():
    seen = {}
    def fake_run(cmd, **kw):
        seen.update(cmd=cmd, **kw)
        out = {"result": "changed labs/app.py", "is_error": False, "total_cost_usd": 0.42,
               "num_turns": 7, "session_id": "s1", "permission_denials": []}
        return NS(returncode=0, stdout=json.dumps(out), stderr="")
    run = ClaudeCLIRunner(claude="claude", run=fake_run)("lab-engineer", "PROMPT", ROOT)
    cmd = seen["cmd"]
    assert cmd[:4] == ["claude", "-p", "--agent", "lab-engineer"]
    assert "acceptEdits" in cmd and "--no-session-persistence" in cmd
    assert "Bash(git *)" in cmd and "--dangerously-skip-permissions" not in cmd
    py = python_cmd(ROOT)
    assert f"PowerShell({py} -m pytest *)" in cmd and f"Bash({py} -m pytest *)" in cmd
    assert not any(t.startswith(("Bash(python ", "PowerShell(python ")) for t in cmd) or py == "python"
    assert seen["input"] == "PROMPT" and seen["cwd"] == ROOT
    assert run.ok and run.summary == "changed labs/app.py" and run.cost_usd == 0.42


def test_cli_runner_reports_errors_without_raising():
    bad_json = lambda cmd, **kw: NS(returncode=1, stdout="not json", stderr="boom")
    r = ClaudeCLIRunner(claude="claude", run=bad_json)("lab-engineer", "P", ROOT)
    assert not r.ok and "boom" in r.summary
    is_err = lambda cmd, **kw: NS(returncode=0, stdout=json.dumps({"is_error": True, "subtype": "error_max_budget_usd"}), stderr="")
    r = ClaudeCLIRunner(claude="claude", run=is_err)("lab-engineer", "P", ROOT)
    assert not r.ok and r.summary == "error_max_budget_usd"
