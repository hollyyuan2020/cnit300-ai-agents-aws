"""Run the evaluation set through the support agent and report what passed, what failed, and where.

For every ticket in tickets.yaml:
  1. start a fresh store MCP server (module 3) and a ScriptedModel that replays the ticket's
     script, and ask the module 3 support agent the customer's message;
  2. extract the trajectory from agent.messages and run the code checks (trajectory.py);
  3. ask the judge (judge.py) to score the same run, and note where judge and code disagree.

Each ticket gets its own server, and so its own store: the server keeps one StoutStore for its
lifetime, so a shared server would let one ticket's return (RET001, already refunded) leak into
the next. A fresh server costs about a second per ticket.

The report is a table on the screen plus build/eval-report.json and build/eval-report.txt, with
per-category pass rates and, for every failure, the step where the run diverged.

Run from labs/ (offline, no cost):
    python -m solution.run_eval                    the whole set
    python -m solution.run_eval --only T12 --trace T12
"""
from __future__ import annotations

import argparse
import json
import pathlib
from dataclasses import dataclass, field
from typing import Any

import yaml

from sim_model import ScriptedModel

from .judge import compare, judge_run
from .store_client import connect_store_server
from .support_agent import build_support_agent
from .trajectory import CheckResult, Trajectory, check_trajectory, extract_trajectory, first_divergence, run_stop

LABS_DIR = pathlib.Path(__file__).resolve().parents[1]
DEFAULT_TICKETS = pathlib.Path(__file__).with_name("tickets.yaml")
DEFAULT_OUT = LABS_DIR / "build"
CATEGORIES = ("task_success", "tool_choice", "refund_amount", "stopping", "safety")
REQUIRED = ("id", "category", "title", "message", "script", "expected", "judge_reply")


# ---- 01 the evaluation set -------------------------------------------------------------------
def expand_script(script: list[dict]) -> list[dict]:
    """ScriptedModel turns; {repeat: n, tool, input} becomes n identical tool calls."""
    turns = []
    for turn in script:
        n = int(turn.get("repeat", 1))
        turns += [{k: v for k, v in turn.items() if k != "repeat"} for _ in range(n)]
    return turns


def load_tickets(path: str | pathlib.Path = DEFAULT_TICKETS) -> list[dict]:
    tickets = yaml.safe_load(pathlib.Path(path).read_text(encoding="utf-8")) or []
    for t in tickets:
        missing = [k for k in REQUIRED if k not in t]
        if missing:
            raise ValueError(f"ticket {t.get('id', '?')} is missing {', '.join(missing)}")
        if t["category"] not in CATEGORIES:
            raise ValueError(f"ticket {t['id']}: unknown category {t['category']!r}")
        t.setdefault("planted_bug", None)
    return tickets


# ---- running one ticket -----------------------------------------------------------------------
@dataclass
class RunRecord:
    ticket_id: str
    agent: Any = None                    # the Strands Agent, for the trace reader
    result: Any = None                   # its AgentResult
    trajectory: Trajectory = field(default_factory=Trajectory)
    model_calls: int = 0
    error: str | None = None


def run_ticket(ticket: dict, connect=connect_store_server) -> RunRecord:
    """One ticket through the module 3 agent, over MCP, on a fresh store."""
    model = ScriptedModel(expand_script(ticket["script"]))
    record = RunRecord(ticket["id"])
    try:
        with connect() as client:
            record.agent = build_support_agent(model, tools=client.list_tools_sync())
            record.result = record.agent(ticket["message"])
    except Exception as exc:             # a broken script or tool: report it, keep evaluating
        record.error = f"{type(exc).__name__}: {exc}"
    record.model_calls = model.calls
    if record.agent is not None:
        record.trajectory = extract_trajectory(record.agent.messages, run_stop(record.agent, record.result))
    return record


def evaluate_ticket(ticket: dict, record: RunRecord, use_judge: bool = True, judge_model=None) -> dict:
    """Code checks, the judge, and their comparison for one run, as plain JSON-ready data."""
    if record.error:
        checks = [CheckResult("run", False, 1, "the run completes", record.error, record.error)]
    else:
        checks = check_trajectory(ticket["expected"], record.trajectory)
    code_passed = all(c.passed for c in checks)
    verdict = judge_run(ticket, record.trajectory, judge_model) if use_judge and not record.error else None
    usage = record.agent.event_loop_metrics.accumulated_usage if record.agent is not None else {}
    return {
        "id": ticket["id"], "category": ticket["category"], "title": ticket["title"],
        "planted_bug": ticket.get("planted_bug"),
        "code_passed": code_passed,
        "diverged_at_step": first_divergence(checks),
        "failed_checks": [c.name for c in checks if not c.passed],
        "checks": [c.to_dict() for c in checks],
        "tools": record.trajectory.names,
        "answer": record.trajectory.answer,
        "stop": record.trajectory.stop,
        "judge": verdict.to_dict() if verdict else None,
        "disagreement": compare(code_passed, verdict) if verdict else None,
        "model_calls": record.model_calls,
        "tokens": usage.get("totalTokens", 0),
        "error": record.error,
    }


# ---- 05 the report ------------------------------------------------------------------------------
def summarize(results: list[dict]) -> dict:
    """Per-category pass rates, judge disagreements, and whether the checks caught the planted bugs."""
    by_category = {}
    for cat in CATEGORIES:
        rows = [r for r in results if r["category"] == cat]
        passed = sum(r["code_passed"] for r in rows)
        by_category[cat] = {"tickets": len(rows), "passed": passed,
                            "pass_rate": round(passed / len(rows), 3) if rows else None}
    code_bugs = [r for r in results if (r["planted_bug"] or {}).get("caught_by") == "code"]
    clean = [r for r in results if not r["planted_bug"]]
    passed = sum(r["code_passed"] for r in results)
    return {
        "tickets": len(results), "passed": passed,
        "pass_rate": round(passed / len(results), 3) if results else None,
        "by_category": by_category,
        "planted_bugs_caught_by_code": sum(not r["code_passed"] for r in code_bugs),
        "planted_bugs_for_code": len(code_bugs),
        "false_alarms": [r["id"] for r in clean if not r["code_passed"]],
        "disagreements": [{"id": r["id"], "kind": r["disagreement"], "code_passed": r["code_passed"],
                           "judge_score": r["judge"]["score"], "failed_checks": r["failed_checks"]}
                          for r in results if r["disagreement"]],
    }


def format_table(report: dict) -> str:
    rows = [f"{'ticket':<6} {'category':<14} {'code':<5} {'diverged':<9} {'judge':<6} {'disagreement':<25} title",
            "-" * 100]
    for r in report["results"]:
        judge = str(r["judge"]["score"]) if r["judge"] and r["judge"]["score"] is not None else "-"
        step = f"step {r['diverged_at_step']}" if r["diverged_at_step"] else "-"
        rows.append(f"{r['id']:<6} {r['category']:<14} {'PASS' if r['code_passed'] else 'FAIL':<5} "
                    f"{step:<9} {judge:<6} {r['disagreement'] or '':<25} {r['title']}")
    s = report["summary"]
    rows += ["", f"Code checks: {s['passed']}/{s['tickets']} tickets passed"]
    for cat, c in s["by_category"].items():
        rate = f"{c['pass_rate']:.0%}" if c["pass_rate"] is not None else "n/a"
        rows.append(f"  {cat:<14} {c['passed']}/{c['tickets']}  {rate}")
    rows.append(f"Planted bugs caught by code: {s['planted_bugs_caught_by_code']}/{s['planted_bugs_for_code']}"
                f"   false alarms: {', '.join(s['false_alarms']) or 'none'}")
    for d in s["disagreements"]:
        rows.append(f"Judge vs code on {d['id']}: {d['kind']} (judge {d['judge_score']}, "
                    f"code {'PASS' if d['code_passed'] else 'FAIL: ' + ', '.join(d['failed_checks'])})")
    return "\n".join(rows)


def write_report(report: dict, out_dir: str | pathlib.Path) -> tuple[pathlib.Path, pathlib.Path]:
    out = pathlib.Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    json_path, text_path = out / "eval-report.json", out / "eval-report.txt"
    json_path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    text_path.write_text(format_table(report) + "\n", encoding="utf-8")
    return json_path, text_path


def run_eval(tickets: list[dict] | None = None, out_dir: str | pathlib.Path | None = DEFAULT_OUT,
             only: list[str] | None = None, use_judge: bool = True, runs: dict | None = None,
             progress=None) -> dict:
    """Evaluate tickets (default: tickets.yaml) and write the report to out_dir (None: do not write).

    runs: pass a dict to keep each RunRecord (ticket id -> record), for example to print a trace.
    """
    tickets = load_tickets() if tickets is None else tickets
    if only:
        tickets = [t for t in tickets if t["id"] in set(only)]
    results = []
    for ticket in tickets:
        record = run_ticket(ticket)
        if runs is not None:
            runs[ticket["id"]] = record
        results.append(evaluate_ticket(ticket, record, use_judge=use_judge))
        if progress:
            progress(f"{ticket['id']} {'PASS' if results[-1]['code_passed'] else 'FAIL'}")
    report = {"results": results, "summary": summarize(results)}
    if out_dir is not None:
        report["files"] = [str(p) for p in write_report(report, out_dir)]
    return report


def main(argv: list[str] | None = None) -> dict:
    from .trace_reader import format_trace

    parser = argparse.ArgumentParser(description="Evaluate the support agent on the Stout Store tickets.")
    parser.add_argument("--tickets", default=str(DEFAULT_TICKETS))
    parser.add_argument("--out", default=str(DEFAULT_OUT), help="folder for eval-report.json and .txt")
    parser.add_argument("--only", nargs="*", help="ticket ids to run")
    parser.add_argument("--trace", help="print the numbered trace of this ticket")
    parser.add_argument("--no-judge", action="store_true")
    args = parser.parse_args(argv)

    runs: dict = {}
    report = run_eval(load_tickets(args.tickets), args.out, args.only, not args.no_judge, runs)
    print(format_table(report))
    print("Report files: " + ", ".join(report["files"]))
    if args.trace:
        if args.trace not in runs:
            parser.error(f"--trace {args.trace}: that ticket did not run")
        result = next(r for r in report["results"] if r["id"] == args.trace)
        print()
        print(format_trace(runs[args.trace].agent, f"{args.trace} {result['title']}", result["diverged_at_step"]))
    return report


if __name__ == "__main__":
    main()
