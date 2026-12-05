"""Programmatic orchestrator (Python + Claude Agent SDK).

Drives: research -> architect -> content/lab -> evaluate -> (revise, bounded) -> PR.
For interactive runs, use the Claude Code subagents in .claude/agents/ instead.

    python -m orchestrator.orchestrator gates modules/cnit381-w2-docker
    python -m orchestrator.orchestrator gates --all --no-rubric       # free, offline
    python -m orchestrator.orchestrator gates modules/... --json      # full report

    python -m orchestrator.orchestrator develop modules/cnit381-w12-ai-agent
        --task "Change SW1's address from .3 to .4 everywhere" --no-rubric   (one line)

Exit code for `gates`: 0 every module passed, 1 a module failed or a gate errored.
Exit code for `develop`: 0 ready_for_pr or already_passing, 1 escalated, 2 could not start.
"""
from __future__ import annotations

import argparse, json, os, pathlib, subprocess, sys, time

from orchestrator import rubric_eval
from orchestrator.agents import python_cmd

ROOT = pathlib.Path(__file__).resolve().parents[1]
MODULES = ROOT / "modules"
MAX_REVISIONS = int(os.environ.get("MAX_REVISIONS", "2"))
OUTPUT_TAIL_LINES = 40                # enough of a pytest log for a reviser to act on
GATE_TIMEOUT_S = 600

# Gate statuses
PASSED, FAILED, ERROR = "passed", "failed", "error"
SKIPPED = "skipped"                   # the caller turned the gate off
NOT_RUN = "not_run"                   # an earlier gate failed, so this one was not attempted


def _tail(text: str, n: int = OUTPUT_TAIL_LINES) -> str:
    lines = text.strip().splitlines()
    return "\n".join(lines[-n:])


def _pytest(args: list[str], cwd: pathlib.Path) -> tuple[int, str]:
    """Run pytest in a subprocess with this interpreter. Returns (returncode, combined output)."""
    proc = subprocess.run([sys.executable, "-m", "pytest", *args], cwd=cwd, capture_output=True,
                          text=True, encoding="utf-8", errors="replace", timeout=GATE_TIMEOUT_S)
    return proc.returncode, proc.stdout + proc.stderr


def _pytest_gate(args: list[str], cwd: pathlib.Path) -> dict:
    start = time.monotonic()
    try:
        code, out = _pytest(args, cwd)
    except subprocess.TimeoutExpired:
        return {"status": ERROR, "detail": f"timed out after {GATE_TIMEOUT_S}s",
                "duration_s": round(time.monotonic() - start, 2)}
    gate = {"returncode": code, "output": _tail(out), "duration_s": round(time.monotonic() - start, 2)}
    if code == 0:
        gate["status"] = PASSED
    elif code == 5:                   # pytest: no tests collected
        gate.update(status=FAILED, detail="no tests were collected")
    elif code == 1:
        gate["status"] = FAILED
    else:                             # 2 interrupted, 3 internal error, 4 usage error
        gate.update(status=ERROR, detail=f"pytest exited with code {code}")
    return gate


def repo_root(module_dir: pathlib.Path) -> pathlib.Path:
    """The curriculum repo a module lives in (modules/<id>/), else this repo."""
    root = module_dir.parent.parent
    if module_dir.parent.name == "modules" and (root / "validation").is_dir():
        return root
    return ROOT


def schema_structure_gate(module_dir: pathlib.Path) -> dict:
    """`make validate`, limited to this module (test ids are the module folder names)."""
    return _pytest_gate(["validation/", "-q", "-k", f"[{module_dir.name}]"], repo_root(module_dir))


def lab_tests_gate(module_dir: pathlib.Path) -> dict:
    """The module's own lab tests, run from the module folder as CI does."""
    if not (module_dir / "tests").is_dir():
        return {"status": FAILED, "detail": "module has no tests/ folder"}
    return _pytest_gate(["tests/", "-q"], module_dir)


def rubric_gate(module_dir: pathlib.Path, model: str, client, write: bool) -> dict:
    """The instructional_quality gate: an LLM scores the module against its rubric."""
    start = time.monotonic()
    try:
        report = rubric_eval.evaluate(module_dir, model=model, client=client, write=write)
    except rubric_eval.EvalError as e:
        return {"status": ERROR, "detail": str(e), "duration_s": round(time.monotonic() - start, 2)}
    except Exception as e:            # e.g. no API key: the SDK raises before any request is sent
        return {"status": ERROR, "detail": f"{type(e).__name__}: {e}",
                "duration_s": round(time.monotonic() - start, 2)}
    return {"status": PASSED if report["passed"] else FAILED,
            "failing_criteria": report["failing_criteria"],
            "report": report,
            "duration_s": round(time.monotonic() - start, 2)}


def run_quality_gates(module_dir, *, rubric: bool = True, model: str = rubric_eval.DEFAULT_MODEL,
                      client=None, write_rubric_report: bool = True) -> dict:
    """Run schema+structure, lab tests, then the rubric eval for one module.

    The rubric eval costs money, so it runs only after the free gates pass.
    Returns {'module', 'passed', 'complete', 'failing', 'gates': {name: {...}}}:
      passed   - no gate failed, errored, or was blocked
      complete - every gate actually ran (False when the rubric was skipped);
                 a module needs passed and complete before it goes to a PR
    """
    module_dir = pathlib.Path(module_dir).resolve()
    if not (module_dir / "module.yaml").exists():
        raise FileNotFoundError(f"{module_dir} has no module.yaml")
    module = rubric_eval.load_module(module_dir)

    gates: dict[str, dict] = {}
    gates["schema_structure"] = schema_structure_gate(module_dir)
    gates["lab_tests"] = lab_tests_gate(module_dir)

    free_ok = all(g["status"] == PASSED for g in gates.values())
    if not rubric:
        gates["instructional_quality"] = {"status": SKIPPED, "detail": "rubric eval turned off"}
    elif not free_ok:
        gates["instructional_quality"] = {"status": NOT_RUN,
                                          "detail": "schema/structure or lab tests failed first"}
    else:
        gates["instructional_quality"] = rubric_gate(module_dir, model, client, write_rubric_report)

    failing = [name for name, g in gates.items() if g["status"] in (FAILED, ERROR, NOT_RUN)]
    root = repo_root(module_dir)
    return {
        "module": module["id"],
        "module_version": module["version"],
        "module_dir": module_dir.relative_to(root).as_posix() if module_dir.is_relative_to(root)
        else str(module_dir),
        "passed": not failing,
        "complete": all(g["status"] != SKIPPED for g in gates.values()),
        "failing": failing,
        "gates": gates,
    }


def print_gates(r: dict) -> None:
    mark = "PASS" if r["passed"] else "FAIL"
    note = "" if r["complete"] else "  (incomplete: a gate was skipped)"
    print(f"{mark}  {r['module']} {r['module_version']}{note}")
    for name, g in r["gates"].items():
        extra = g.get("detail") or ""
        if g.get("failing_criteria"):
            extra = "failing criteria: " + ", ".join(g["failing_criteria"])
        print(f"  {g['status']:<8} {name:<22} {extra}")
        if g["status"] in (FAILED, ERROR) and g.get("output"):
            for line in g["output"].splitlines()[-10:]:
                print(f"           | {line}")


# ---------------- develop_module: agents + bounded revision loop ----------------
# Which subagent fixes which failing gate (first failing gate wins).
GATE_AGENT = {
    "schema_structure": "curriculum-architect",
    "lab_tests": "lab-engineer",
    "instructional_quality": "content-developer",
}
PROTECTED_FIELDS = "version, status, reviewed_by, changelog"


class OrchestratorError(Exception):
    """develop_module cannot start safely (dirty tree, bad path, git failure)."""


def _git(root: pathlib.Path, *args: str) -> str:
    proc = subprocess.run(["git", *args], cwd=root, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        raise OrchestratorError(f"git {' '.join(args)} failed: {proc.stderr.strip()}")
    return proc.stdout


def _changed_paths(root: pathlib.Path) -> set[str]:
    """Tracked changes and untracked files (gitignored files excluded), repo-relative."""
    out = _git(root, "status", "--porcelain", "--untracked-files=all")
    paths = set()
    for line in out.splitlines():
        path = line[3:].strip().strip('"')
        if " -> " in path:                                  # rename: keep the new name
            path = path.split(" -> ", 1)[1]
        paths.add(path)
    return paths


def _ready(gates: dict, rubric: bool) -> bool:
    return gates["passed"] and (gates["complete"] or not rubric)


def _gate_feedback(gates: dict) -> str:
    """The failing part of a gates report, as text an agent can act on."""
    parts = []
    for name in gates["failing"]:
        g = gates["gates"][name]
        lines = [f'<gate name="{name}" status="{g["status"]}">']
        if g.get("detail"):
            lines.append(g["detail"])
        if g.get("output"):
            lines.append(g["output"])
        for s in (g.get("report") or {}).get("scores", []):
            if s["criterion_id"] in g.get("failing_criteria", []):
                lines.append(f'- criterion {s["criterion_id"]}: score {s["score"]} '
                             f'(needs {g["report"]["pass_threshold"]}). {s["rationale"]} '
                             f'Fix: {s["suggested_fix"]}')
        lines.append("</gate>")
        parts.append("\n".join(lines))
    return "\n\n".join(parts)


def agent_prompt(module_rel: str, module_id: str, instructions: str, feedback: str = "",
                 python: str = "python") -> str:
    fb = f"\n\nQuality-gate results to fix:\n\n{feedback}" if feedback else ""
    return f"""You are working on one curriculum module: {module_rel}/ (id {module_id}).

Rules:
- Edit only files inside {module_rel}/. Do not touch anything else in the repo.
- In module.yaml, do not change {PROTECTED_FIELDS}; a person sets those on approval.
- Never write secrets (API keys, passwords, tokens). Do not run git.
- Follow CLAUDE.md and the module's existing structure.
- To run the module's tests, use exactly this command from the repo root (the only shell
  command allowed): {python} -m pytest {module_rel}/tests -q

Task: {instructions}{fb}

When you are done, reply with a short summary of what you changed and why."""


def _write_build(root: pathlib.Path, name: str, text: str) -> pathlib.Path:
    out = root / "build" / "orchestrator"
    out.mkdir(parents=True, exist_ok=True)
    path = out / name
    path.write_text(text, encoding="utf-8")
    return path


def _pr_body(gates: dict, history: list[dict], task: str | None, rubric: bool) -> str:
    rows = "\n".join(f"| {name} | {g['status']} |" for name, g in gates["gates"].items())
    def quoted(text: str) -> str:
        return "\n".join("> " + line for line in text.strip().splitlines()) or "> (no summary)"
    rounds = "\n\n".join(f"{i}. **{h['agent']}** ({h['reason']}{'' if h['ok'] else ', ended with an error'})\n\n"
                         f"{quoted(h['summary'])}"
                         for i, h in enumerate(history, 1)) or "(no agent runs)"
    note = "" if rubric else ("\n> The rubric eval (instructional_quality) was **skipped**; "
                              "run `make eval MODULE=...` before approving.\n")
    return f"""## {gates['module']}: orchestrator revision

{('Task: ' + task) if task else 'Quality-gate repair.'}

### Quality gates (after the last revision)
| gate | status |
|---|---|
{rows}
{note}
### Agent runs
{rounds}

### Before approving
- Review the diff; agents edited only `{gates['module_dir']}/`.
- On approval: bump `version` (semver), set `status`/`reviewed_by`, and add a `changelog` line naming this PR.
"""


def develop_module(module_dir, *, task: str | None = None, task_agent: str = "content-developer",
                   rubric: bool = True, max_revisions: int = MAX_REVISIONS, runner=None,
                   commit: bool = True, push: bool = False, branch: str | None = None,
                   model: str = rubric_eval.DEFAULT_MODEL, client=None) -> dict:
    """Develop or repair one module: optional task -> gates -> bounded revisions -> PR prep.

    1. If `task` is given, `task_agent` does it first.
    2. Run the quality gates. While they fail, hand the failing report to the agent that
       owns the first failing gate, then re-run, at most `max_revisions` times.
    3. Ready: commit the module's changes on a new branch, write the PR text to
       build/orchestrator/, and push only if `push`. Never merges, never opens the PR.
       Not ready, or an agent edited outside the module: stop, leave the changes
       uncommitted for a person, and write the failing report to build/orchestrator/.
    Returns {'status': 'already_passing' | 'ready_for_pr' | 'escalated', ...}.
    """
    from orchestrator.agents import ClaudeCLIRunner
    runner = runner or ClaudeCLIRunner()
    module_dir = pathlib.Path(module_dir).resolve()
    root = repo_root(module_dir)
    if not (module_dir / "module.yaml").exists() or not module_dir.is_relative_to(root / "modules"):
        raise OrchestratorError(f"{module_dir} is not a module folder under {root / 'modules'}")
    module = rubric_eval.load_module(module_dir)
    rel = module_dir.relative_to(root).as_posix()

    baseline = _changed_paths(root)                     # e.g. untracked files in sources/
    tracked_dirty = _git(root, "status", "--porcelain", "--untracked-files=no").strip()
    if tracked_dirty or any(p.startswith(rel + "/") for p in baseline):
        raise OrchestratorError("commit or stash your changes first; the working tree must be "
                                f"clean (tracked files, and nothing new under {rel}/)")
    if commit:
        stamp = time.strftime("%Y%m%d-%H%M")
        branch = branch or f"module/{module_dir.name}-rev-{stamp}"
        _git(root, "switch", "-c", branch)

    history: list[dict] = []

    def run_agent(agent: str, reason: str, instructions: str, feedback: str = "") -> str | None:
        """Run one agent; return an escalation reason if it stepped outside the module."""
        res = runner(agent, agent_prompt(rel, module["id"], instructions, feedback, python_cmd(root)), root)
        history.append({"agent": agent, "reason": reason, "ok": res.ok, "summary": res.summary,
                        "cost_usd": res.cost_usd, "num_turns": res.num_turns,
                        "permission_denials": res.permission_denials})
        outside = sorted(p for p in _changed_paths(root) - baseline if not p.startswith(rel + "/"))
        if outside:
            return f"{agent} changed files outside {rel}/: {', '.join(outside)}"
        return None

    def finish(status: str, gates: dict | None, reason: str = "") -> dict:
        result = {"status": status, "module": module["id"], "module_dir": rel, "branch": branch,
                  "reason": reason, "revisions": revisions, "history": history, "gates": gates,
                  "cost_usd": round(sum(h["cost_usd"] or 0 for h in history), 4)}
        stem = module_dir.name
        _write_build(root, f"{stem}-run.json", json.dumps(result, indent=2, ensure_ascii=False) + "\n")
        if status == "escalated":
            fb = _gate_feedback(gates) if gates else ""
            result["escalation_file"] = str(_write_build(root, f"{stem}-escalation.md",
                f"# {module['id']}: needs a person\n\n{reason}\n\nChanges are left uncommitted"
                f"{' on branch ' + branch if branch else ''}.\n\n{fb}\n"))
        return result

    revisions = 0
    if task:
        bad = run_agent(task_agent, "task", task)
        if bad:
            return finish("escalated", None, bad)

    gates_kw = dict(rubric=rubric, model=model, client=client)
    gates = run_quality_gates(module_dir, **gates_kw)
    while not _ready(gates, rubric) and revisions < max_revisions:
        first = gates["failing"][0]
        revisions += 1
        bad = run_agent(GATE_AGENT[first], f"revision {revisions}: {first}",
                        f"The {first} gate failed. Find the cause and fix it.", _gate_feedback(gates))
        if bad:
            return finish("escalated", gates, bad)
        gates = run_quality_gates(module_dir, **gates_kw)

    if not _ready(gates, rubric):
        return finish("escalated", gates,
                      f"gates still failing after {revisions} revision(s) (MAX_REVISIONS={max_revisions}): "
                      + ", ".join(gates["failing"]))

    changed = sorted(_changed_paths(root) - baseline)
    if not [p for p in changed if not p.endswith("/" + rubric_eval.REPORT_NAME)]:
        if commit:                                      # nothing to keep: drop the empty branch
            _git(root, "switch", "-")
            _git(root, "branch", "-D", branch)
        return {**finish("already_passing", gates), "branch": None}

    result = finish("ready_for_pr", gates)
    result["pr_body_file"] = str(_write_build(root, f"{module_dir.name}-pr.md",
                                              _pr_body(gates, history, task, rubric)))
    if commit:
        _git(root, "add", "--", rel)
        msg = f"{module['id']}: {'task' if task else 'gate repair'} via orchestrator ({revisions} revision(s))"
        _git(root, "commit", "-q", "-m", msg)
        result["commit"] = _git(root, "rev-parse", "--short", "HEAD").strip()
        if push:
            _git(root, "push", "-u", "origin", branch)
            result["pushed"] = True
    return result


def print_develop(r: dict) -> None:
    print(f"{r['status'].upper()}  {r['module']}  revisions={r['revisions']}  "
          f"agent cost≈${r['cost_usd']}  branch={r.get('branch')}")
    for h in r["history"]:
        print(f"  {'ok ' if h['ok'] else 'ERR'} {h['agent']:<22} {h['reason']}")
    if r.get("reason"):
        print(f"  reason: {r['reason']}")
    for key in ("commit", "pr_body_file", "escalation_file"):
        if r.get(key):
            print(f"  {key}: {r[key]}")


# ---------------- CLI ----------------
def main(argv=None, client=None) -> int:
    ap = argparse.ArgumentParser(description="Curriculum orchestrator.")
    sub = ap.add_subparsers(dest="cmd", required=True)
    g = sub.add_parser("gates", help="run the quality gates for modules")
    g.add_argument("modules", nargs="*", help="module folders, e.g. modules/cnit381-w2-docker")
    g.add_argument("--all", action="store_true", help="every folder under modules/")
    g.add_argument("--no-rubric", action="store_true", help="skip the paid rubric eval")
    g.add_argument("--model", default=rubric_eval.DEFAULT_MODEL)
    g.add_argument("--json", action="store_true", help="print the full reports as JSON")
    d = sub.add_parser("develop", help="revise one module with subagents until the gates pass")
    d.add_argument("module", help="module folder, e.g. modules/cnit381-w12-ai-agent")
    d.add_argument("--task", help="a change to make first, e.g. 'Change SW1 to .4 everywhere'")
    d.add_argument("--task-agent", default="content-developer", choices=sorted(set(GATE_AGENT.values())))
    d.add_argument("--no-rubric", action="store_true", help="skip the paid rubric eval")
    d.add_argument("--max-revisions", type=int, default=MAX_REVISIONS)
    d.add_argument("--no-commit", action="store_true", help="leave changes uncommitted, no branch")
    d.add_argument("--push", action="store_true", help="push the branch when ready (never opens a PR)")
    d.add_argument("--model", default=rubric_eval.DEFAULT_MODEL, help="rubric judge model")
    args = ap.parse_args(argv)

    if args.cmd == "develop":
        try:
            r = develop_module(args.module, task=args.task, task_agent=args.task_agent,
                               rubric=not args.no_rubric, max_revisions=args.max_revisions,
                               commit=not args.no_commit, push=args.push, model=args.model,
                               client=client)
        except OrchestratorError as e:
            print(f"ERROR: {e}", file=sys.stderr)
            return 2
        print_develop(r)
        return 0 if r["status"] in ("ready_for_pr", "already_passing") else 1

    dirs = sorted(p for p in MODULES.iterdir() if (p / "module.yaml").exists()) if args.all \
        else [pathlib.Path(m).resolve() for m in args.modules]
    if not dirs:
        g.error("give one or more module folders, or --all")

    reports = [run_quality_gates(d, rubric=not args.no_rubric, model=args.model, client=client)
               for d in dirs]
    if args.json:
        print(json.dumps(reports, indent=2, ensure_ascii=False))
    else:
        for r in reports:
            print_gates(r)
    return 0 if all(r["passed"] for r in reports) else 1


if __name__ == "__main__":
    sys.exit(main())
