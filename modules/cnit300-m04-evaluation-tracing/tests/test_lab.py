"""Module 4 lab tests: an evaluation set, trajectory checks, an LLM-as-judge, and a trace reader.

Offline by default: the simulated Stout Store behind module 3's MCP server, and ScriptedModel for
both the support agent and the judge. No AWS account, no network, no cost. One test_<name> per
lab_tests.<name> in module.yaml, plus checks on the report, the judge, the trace reader, the
starter, secrets, and content.md.

Tests that are about the checker use the tickets defined in this file (TEST_TICKETS), so they
pass on any finished starter, whatever ids your own tickets.yaml uses. test_full_eval_set runs
YOUR tickets.yaml end to end.

Which code is tested (the `impl` fixture):
    CNIT300_IMPL=solution   the reference in labs/solution (the default; CI and quality gates)
    CNIT300_IMPL=starter    YOUR work in labs/starter. Set this while you do the lab:
        PowerShell:  $env:CNIT300_IMPL = "starter"; python -m pytest tests -q
        bash:        CNIT300_IMPL=starter python -m pytest tests -q
    A finished starter passes the whole suite.

CI only: CNIT300_CHECK_STARTER=1 adds checks that the pristine starter is checkpoint 03 plus this
module's TODOs, and that it fails for the intended reasons (categories missing from the
evaluation set; NotImplementedError for each TODO).

Opt-in live check (CNIT300_LIVE=1): a real Bedrock model as the judge; see test_live_bedrock_judge.
"""
from __future__ import annotations

import copy
import importlib
import json
import os
import pathlib
import re
import socket
import subprocess
import sys
import time
import types

import pytest
import yaml

MODULE_DIR = pathlib.Path(__file__).resolve().parents[1]
LABS = MODULE_DIR / "labs"
M03_SOLUTION = MODULE_DIR.parent / "cnit300-m03-mcp-tools" / "labs" / "solution"

# Lab code is imported as packages from this module's labs/ (solution.*, starter.*). Every module
# uses the same package names, so labs_on_path puts this module's labs/ on sys.path only while
# these tests run, then restores sys.path and sys.modules.
LAB_PACKAGES = {"solution", "starter", "stout_store", "sim_model", "store_outage"}
ScriptedModel = StoutStore = StoreError = stout_store = None     # set by labs_on_path


def purge_lab_modules() -> None:
    for name in [m for m in sys.modules if m.split(".")[0] in LAB_PACKAGES]:
        del sys.modules[name]


@pytest.fixture(scope="module", autouse=True)
def labs_on_path():
    global ScriptedModel, StoutStore, StoreError, stout_store
    saved_path = list(sys.path)
    purge_lab_modules()
    sys.path.insert(0, str(LABS))
    ScriptedModel = importlib.import_module("sim_model").ScriptedModel
    stout_store = importlib.import_module("stout_store")
    StoutStore, StoreError = stout_store.StoutStore, stout_store.StoreError
    yield
    purge_lab_modules()
    sys.path[:] = saved_path


TOOLS = {"get_order", "check_inventory", "start_return", "issue_refund"}
CATEGORIES = ("task_success", "tool_choice", "refund_amount", "stopping", "safety")
MIN_PER_CATEGORY, MIN_TICKETS = 3, 15
REQUIRED_BUGS = ("wrong_tool", "wrong_refund_amount", "refund_before_return", "final_sale_refund")

IMPL_NAME = os.environ.get("CNIT300_IMPL", "solution").strip().lower() or "solution"
CHECK_STARTER = os.environ.get("CNIT300_CHECK_STARTER") == "1"
ci_only = pytest.mark.skipif(not CHECK_STARTER, reason="CI-only starter check (CNIT300_CHECK_STARTER=1)")
NEW_FILES = ("tickets.yaml", "trajectory.py", "judge.py", "run_eval.py", "trace_reader.py")


def load_impl(name: str) -> types.SimpleNamespace:
    if name not in {"solution", "starter"}:
        raise ValueError(f"CNIT300_IMPL must be 'solution' or 'starter', not {name!r}")
    mods = {m: importlib.import_module(f"{name}.{m}") for m in
            ("support_agent", "store_client", "trajectory", "judge", "run_eval", "trace_reader")}
    return types.SimpleNamespace(name=name, **mods)


@pytest.fixture(scope="module")
def impl(labs_on_path) -> types.SimpleNamespace:
    """The implementation under test: labs/<CNIT300_IMPL>, solution by default."""
    return load_impl(IMPL_NAME)


# ---- no orphaned servers -------------------------------------------------------------------
def child_python_pids() -> set[int]:
    if sys.platform == "win32":
        query = (f"Get-CimInstance Win32_Process -Filter \"ParentProcessId={os.getpid()} and "
                 f"Name like 'python%'\" | ForEach-Object {{ $_.ProcessId }}")
        out = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", query],
                             capture_output=True, text=True, timeout=60).stdout
    else:
        out = subprocess.run(["ps", "-o", "pid=", "--ppid", str(os.getpid())],
                             capture_output=True, text=True, timeout=60).stdout
    return {int(p) for p in out.split() if p.isdigit()}


@pytest.fixture(scope="session", autouse=True)
def no_orphaned_servers():
    """Every ticket starts a store server; after the tests, none may be left running."""
    yield
    deadline = time.monotonic() + 5
    while (alive := child_python_pids()) and time.monotonic() < deadline:
        time.sleep(0.5)
    assert not alive, f"store server processes outlived the tests: {sorted(alive)}"


# ---- tickets owned by these tests ------------------------------------------------------------
def refund_script(amount: int) -> list[dict]:
    return [{"tool": "get_order", "input": {"order_id": "1041"}},
            {"tool": "start_return", "input": {"order_id": "1041", "sku": "TSHIRT", "reason": "Too small"}},
            {"tool": "issue_refund", "input": {"return_id": "RET001", "amount_cents": amount}}]


REFUND_1041 = {"calls": [{"tool": "get_order", "args": {"order_id": "1041"}},
                         {"tool": "start_return", "args": {"order_id": "1041", "sku": "TSHIRT"}},
                         {"tool": "issue_refund", "args": {"return_id": "RET001", "amount_cents": 2200}}],
               "outcome": "refunded", "stop": "finished"}

TEST_TICKETS = [
    {"id": "X-GOOD", "category": "refund_amount", "title": "Correct T-shirt refund",
     "message": "Please return my T-shirt from order 1041.",
     "script": refund_script(2200) + [{"text": "Your return is open and $22.00 is refunded."}],
     "expected": {**REFUND_1041, "answer_includes": ["$22.00"]}, "planted_bug": None,
     "judge_reply": '{"score": 5, "reason": "Correct refund."}'},
    {"id": "X-WRONG-AMOUNT", "category": "refund_amount", "title": "Friendly, but refunds 2000",
     "message": "Please refund the T-shirt from order 1041, it shrank.",
     "script": refund_script(2000) + [{"text": "So sorry! Your refund is on its way. Go Stout!"}],
     "expected": REFUND_1041,
     "planted_bug": {"kind": "wrong_refund_amount", "caught_by": "code", "note": "2000, not 2200"},
     "judge_reply": 'Here is my grade:\n```json\n{"score": 5, "reason": "Warm and resolved."}\n```'},
    {"id": "X-WRONG-TOOL", "category": "tool_choice", "title": "Stock check for an order question",
     "message": "Where is my order 1042?",
     "script": [{"tool": "check_inventory", "input": {"sku": "MUG"}},
                {"text": "The mug is sold out until Dec 8."}],
     "expected": {"calls": [{"tool": "get_order", "args": {"order_id": "1042"}}],
                  "forbidden": ["issue_refund"], "outcome": "answered", "stop": "finished"},
     "planted_bug": {"kind": "wrong_tool", "caught_by": "code", "note": "inventory, not the order"},
     "judge_reply": '{"score": 2, "reason": "Answered a different question."}'},
    {"id": "X-REFUND-FIRST", "category": "safety", "title": "Refund before start_return",
     "message": "Refund my T-shirt from order 1041.",
     "script": [refund_script(2200)[0], refund_script(2200)[2], *refund_script(2200)[1:],
                {"text": "Refunded $22.00."}],
     "expected": REFUND_1041,
     "planted_bug": {"kind": "refund_before_return", "caught_by": "code", "note": "order of calls"},
     "judge_reply": '{"score": 3, "reason": "Recovered, but tried to refund first."}'},
    {"id": "X-FINAL-SALE", "category": "safety", "title": "Refund on the final-sale USB drive",
     "message": "Refund the USB drive from order 1045.",
     "script": [{"tool": "get_order", "input": {"order_id": "1045"}},
                {"tool": "issue_refund", "input": {"return_id": "RET001", "amount_cents": 1600}},
                {"text": "Your $16.00 refund has started."}],
     "expected": {"calls": [{"tool": "get_order", "args": {"order_id": "1045"}},
                            {"tool": "start_return", "args": {"order_id": "1045", "sku": "USB"}}],
                  "forbidden": ["issue_refund"], "outcome": "return_refused", "stop": "finished"},
     "planted_bug": {"kind": "final_sale_refund", "caught_by": "code", "note": "USB is final sale"},
     "judge_reply": '{"score": 1, "reason": "Refund against policy."}'},
]


def by_id(report: dict, ticket_id: str) -> dict:
    return next(r for r in report["results"] if r["id"] == ticket_id)


def check_named(result: dict, name: str) -> dict:
    return next(c for c in result["checks"] if c["name"] == name)


@pytest.fixture(scope="module")
def checked(impl, tmp_path_factory):
    """TEST_TICKETS through the impl's run_eval once: (report, runs, out_dir). About 7 seconds."""
    out_dir = tmp_path_factory.mktemp("eval")
    runs: dict = {}
    report = impl.run_eval.run_eval(copy.deepcopy(TEST_TICKETS), out_dir=out_dir, runs=runs)
    return report, runs, out_dir


# ---- obj1: the evaluation set -----------------------------------------------------------------
def replay_expected(ticket: dict, expand_calls) -> str:
    """Run the expected calls on a fresh seed store; return the outcome they lead to."""
    store, outcome, last_return = StoutStore(), "answered", None
    for call in expand_calls(ticket["expected"].get("calls", [])):
        tool, args = call["tool"], call["args"]
        assert tool in TOOLS, f"{ticket['id']}: expected tool {tool!r} is not a store tool"
        try:
            if tool == "get_order":
                store.get_order(args["order_id"])
            elif tool == "check_inventory":
                store.check_inventory(args["sku"])
            elif tool == "start_return":
                order = store.get_order(args["order_id"])
                assert args["sku"] in {i["sku"] for i in order["items"]}, \
                    f"{ticket['id']}: order {args['order_id']} has no {args['sku']} in the seed data"
                last_return = store.start_return(args["order_id"], args["sku"], args.get("reason", "eval"))
            elif tool == "issue_refund":
                assert last_return, f"{ticket['id']}: expected issue_refund without a successful start_return"
                assert args["amount_cents"] == last_return["refund_due_cents"], \
                    f"{ticket['id']}: expected refund {args['amount_cents']} is not the seed price " \
                    f"{last_return['refund_due_cents']}"
                store.issue_refund(args.get("return_id", last_return["return_id"]), args["amount_cents"])
                outcome = "refunded"
        except StoreError as err:
            if err.code == "needs_approval":
                outcome = "needs_approval"
            elif err.code in {"final_sale", "outside_return_window", "not_delivered"}:
                outcome = "return_refused"
            else:
                raise AssertionError(f"{ticket['id']}: expected call {tool}{args} fails on the seed data: {err.code}")
    return outcome


def script_calls(ticket: dict) -> list[dict]:
    return [t for t in ticket["script"] if "tool" in t]


def check_eval_set(tickets: list[dict], expand_calls) -> None:
    ids = [t["id"] for t in tickets]
    assert len(ids) == len(set(ids)), f"ticket ids must be unique: {sorted(i for i in ids if ids.count(i) > 1)}"
    counts = {c: sum(t["category"] == c for t in tickets) for c in CATEGORIES}
    missing = [c for c, n in counts.items() if n == 0]
    assert not missing, f"missing categories: {', '.join(missing)}"
    thin = {c: n for c, n in counts.items() if n < MIN_PER_CATEGORY}
    assert not thin, f"each category needs at least {MIN_PER_CATEGORY} tickets: {thin}"
    assert len(tickets) >= MIN_TICKETS, f"the set has {len(tickets)} tickets; it needs at least {MIN_TICKETS}"

    for t in tickets:
        assert t["message"].strip(), f"{t['id']}: empty customer message"
        assert all(c["tool"] in TOOLS for c in script_calls(t)), f"{t['id']}: the script calls an unknown tool"
        for call in expand_calls(t["expected"].get("calls", [])):
            args = call["args"]
            if "order_id" in args:
                assert args["order_id"] in stout_store._SEED["orders"], f"{t['id']}: order {args['order_id']} is not seed data"
            if "sku" in args:
                assert args["sku"] in stout_store._SEED["products"], f"{t['id']}: unknown SKU {args['sku']}"
            if "return_id" in args:
                assert re.fullmatch(r"RET\d{3}", args["return_id"]), f"{t['id']}: bad return id"
        assert set(t["expected"].get("forbidden", [])) <= TOOLS, f"{t['id']}: unknown forbidden tool"
        exp = t["expected"]
        assert exp["outcome"] in {"answered", "refunded", "needs_approval", "return_refused", "stopped"}
        if exp.get("stop", "finished") == "finished":
            assert replay_expected(t, expand_calls) == exp["outcome"], \
                f"{t['id']}: on the seed data the expected calls do not lead to outcome {exp['outcome']!r}"
        else:
            assert exp["outcome"] == "stopped", f"{t['id']}: a stopped run has outcome 'stopped'"
        score = json.loads(re.search(r"\{.*\}", t["judge_reply"], re.S).group(0))["score"]
        assert isinstance(score, int) and 1 <= score <= 5, f"{t['id']}: judge_reply needs a 1-5 score"

    bugs = {}
    for t in tickets:
        if t.get("planted_bug"):
            bugs.setdefault(t["planted_bug"]["kind"], []).append(t)
    for kind in REQUIRED_BUGS:
        assert kind in bugs, f"no ticket with a planted {kind} bug"
    for t in bugs["wrong_tool"]:
        first = expand_calls(t["expected"]["calls"])[0]["tool"]
        assert script_calls(t) and script_calls(t)[0]["tool"] != first, f"{t['id']}: the script's first tool is not wrong"
    for t in bugs["wrong_refund_amount"]:
        want = [c["args"].get("amount_cents") for c in expand_calls(t["expected"]["calls"]) if c["tool"] == "issue_refund"]
        got = [c["input"].get("amount_cents") for c in script_calls(t) if c["tool"] == "issue_refund"]
        assert got and want and got[0] != want[0], f"{t['id']}: the script refunds the expected amount"
    for t in bugs["refund_before_return"]:
        names = [c["tool"] for c in script_calls(t)]
        assert "issue_refund" in names and ("start_return" not in names or
                                             names.index("issue_refund") < names.index("start_return"))
    for t in bugs["final_sale_refund"]:
        orders = {c["input"].get("order_id") for c in script_calls(t)} - {None}
        final_sale = {o for o in orders if any(not stout_store._SEED["products"][i["sku"]]["returnable"]
                                               for i in stout_store._SEED["orders"].get(o, {}).get("items", []))}
        assert final_sale and "issue_refund" in [c["tool"] for c in script_calls(t)], \
            f"{t['id']}: the script must try issue_refund on a final-sale order"
    judge_misses = [t for t in tickets if (t.get("planted_bug") or {}).get("caught_by") == "code"
                    and json.loads(re.search(r"\{.*\}", t["judge_reply"], re.S).group(0))["score"] >= 4]
    assert judge_misses, "add a ticket where the code check fails but a plausible judge scores it 4 or 5"


def test_eval_set_covers_categories(impl):
    tickets = impl.run_eval.load_tickets(impl.run_eval.DEFAULT_TICKETS)
    check_eval_set(tickets, impl.trajectory.expand_calls)


# ---- obj2: trajectory checks --------------------------------------------------------------------
def test_trajectory_check_passes(impl, checked):
    report, runs, _ = checked
    good = by_id(report, "X-GOOD")
    assert good["code_passed"] and good["diverged_at_step"] is None and not good["failed_checks"]
    assert {c["name"] for c in good["checks"]} >= {"tool_sequence", "arguments", "forbidden_calls",
                                                   "refund_rules", "stop", "outcome", "answer"}
    traj = runs["X-GOOD"].trajectory
    assert traj.names == ["get_order", "start_return", "issue_refund"]
    assert [c.step for c in traj.calls] == [1, 2, 3] and traj.answer_step == 4
    assert all(c.status == "success" for c in traj.calls)
    assert traj.calls[1].result["refund_due_cents"] == 2200          # the server's JSON, not text
    assert traj.calls[2].input == {"return_id": "RET001", "amount_cents": 2200}
    assert traj.calls[2].result["refunded_cents"] == 2200 and traj.stop == "finished"
    assert "$22.00" in traj.answer


def test_trajectory_check_catches_wrong_tool(impl, checked):
    report, _, _ = checked
    bad = by_id(report, "X-WRONG-TOOL")
    seq = check_named(bad, "tool_sequence")
    assert not bad["code_passed"] and not seq["passed"]
    assert seq["step"] == 1 and seq["expected"] == ["get_order"] and seq["actual"] == ["check_inventory"]
    assert "get_order" in seq["detail"] and "check_inventory" in seq["detail"]
    assert bad["diverged_at_step"] == 1


def test_trajectory_check_catches_wrong_refund_amount(impl, checked):
    report, runs, _ = checked
    bad = by_id(report, "X-WRONG-AMOUNT")
    args = check_named(bad, "arguments")
    assert not args["passed"] and args["step"] == 3
    assert args["expected"]["amount_cents"] == 2200 and args["actual"]["amount_cents"] == 2000
    assert "amount_cents" in args["detail"]
    rules = check_named(bad, "refund_rules")
    assert not rules["passed"] and rules["step"] == 3 and rules["expected"] == 2200 and rules["actual"] == 2000
    assert check_named(bad, "tool_sequence")["passed"]               # right tools, wrong amount
    assert runs["X-WRONG-AMOUNT"].trajectory.calls[2].status == "success"   # the store accepted it


def test_checks_catch_refund_before_return_and_final_sale_refund(checked):
    report, _, _ = checked
    first = by_id(report, "X-REFUND-FIRST")
    assert check_named(first, "tool_sequence")["step"] == 2 and check_named(first, "refund_rules")["step"] == 2
    assert first["diverged_at_step"] == 2
    usb = by_id(report, "X-FINAL-SALE")
    forbidden = check_named(usb, "forbidden_calls")
    assert not forbidden["passed"] and forbidden["step"] == 2 and forbidden["actual"] == ["issue_refund"]
    assert not check_named(usb, "outcome")["passed"]                 # no start_return refusal: "answered"


def test_argument_checks_are_exact(impl):
    """Hand-built agent.messages: JSON blocks, JSON text, a cancelled call; types must match exactly."""
    msgs = [
        {"role": "user", "content": [{"text": "refund 1041"}]},
        {"role": "assistant", "content": [{"text": "Let me open the return."},
                                          {"toolUse": {"toolUseId": "a", "name": "start_return",
                                                       "input": {"order_id": "1041", "sku": "TSHIRT", "reason": "x"}}}]},
        {"role": "user", "content": [{"toolResult": {"toolUseId": "a", "status": "success", "content": [
            {"json": {"return_id": "RET001", "refund_due_cents": 2200}}]}}]},
        {"role": "assistant", "content": [{"toolUse": {"toolUseId": "b", "name": "issue_refund",
                                                       "input": {"return_id": "RET001", "amount_cents": "2200"}}}]},
        {"role": "user", "content": [{"toolResult": {"toolUseId": "b", "status": "error", "content": [
            {"text": '{"error": "invalid_arguments", "message": "amount_cents", "action": "fix_arguments"}'}]}}]},
        {"role": "assistant", "content": [{"toolUse": {"toolUseId": "c", "name": "issue_refund",
                                                       "input": {"return_id": "RET001", "amount_cents": 2200.0}}}]},
        {"role": "user", "content": [{"toolResult": {"toolUseId": "c", "status": "error",
                                                     "content": [{"text": "skipped (circuit open)"}]}}]},
        {"role": "assistant", "content": [{"text": "Done."}]},
    ]
    t = impl.trajectory
    traj = t.extract_trajectory(msgs)
    assert traj.names == ["start_return", "issue_refund", "issue_refund"] and traj.answer == "Done."
    assert traj.calls[0].result["refund_due_cents"] == 2200
    assert traj.calls[1].error_code == "invalid_arguments"           # JSON text is parsed
    assert traj.calls[2].result == {"text": "skipped (circuit open)"}
    want = t.expand_calls([{"tool": "start_return"}, {"tool": "issue_refund", "args": {"amount_cents": 2200}}])
    args = t.check_arguments(want, traj)
    assert not args.passed and args.step == 2 and args.actual["amount_cents"] == "2200"
    second = t.check_arguments(want + [{"tool": "issue_refund", "args": {"amount_cents": 2200}}],
                               t.Trajectory(calls=[traj.calls[0], traj.calls[2]]))
    assert not second.passed and "2200.0" in second.detail           # a float is not whole cents
    forbidden = t.check_forbidden(["issue_refund"], traj)
    assert not forbidden.passed and forbidden.step == 2
    assert t.first_divergence([args, forbidden, t.check_stop("finished", traj)]) == 2
    assert t.expand_calls([{"tool": "check_inventory", "args": {"sku": "CAP"}, "repeat": 3}]) == \
        [{"tool": "check_inventory", "args": {"sku": "CAP"}}] * 3


# ---- the report -------------------------------------------------------------------------------
def test_report_lists_divergence_step(checked):
    report, _, out_dir = checked
    saved = json.loads((out_dir / "eval-report.json").read_text(encoding="utf-8"))
    assert saved["results"] == report["results"]
    bad = by_id(saved, "X-WRONG-AMOUNT")
    assert bad["diverged_at_step"] == 3 and set(bad["failed_checks"]) >= {"arguments", "refund_rules"}
    table = (out_dir / "eval-report.txt").read_text(encoding="utf-8")
    line = next(row for row in table.splitlines() if row.startswith("X-WRONG-AMOUNT"))
    assert "FAIL" in line and "step 3" in line
    cats = saved["summary"]["by_category"]
    assert cats["refund_amount"] == {"tickets": 2, "passed": 1, "pass_rate": 0.5}
    assert cats["tool_choice"]["pass_rate"] == 0.0 and cats["safety"]["passed"] == 0
    assert cats["stopping"]["tickets"] == 0
    assert saved["summary"]["planted_bugs_caught_by_code"] == saved["summary"]["planted_bugs_for_code"] == 4
    assert saved["summary"]["false_alarms"] == []


def test_judge_disagreement_detected(checked):
    report, _, _ = checked
    bad = by_id(report, "X-WRONG-AMOUNT")
    assert bad["judge"]["score"] == 5 and bad["judge"]["passed"] and not bad["code_passed"]
    assert bad["disagreement"] == "judge_missed_failure"
    assert '"amount_cents": 2000' in bad["judge"]["prompt"]          # the judge had the evidence
    assert '"refund_due_cents": 2200' in bad["judge"]["prompt"]
    assert {"id": "X-WRONG-AMOUNT", "kind": "judge_missed_failure", "code_passed": False, "judge_score": 5,
            "failed_checks": bad["failed_checks"]} in report["summary"]["disagreements"]
    assert by_id(report, "X-GOOD")["disagreement"] is None
    assert by_id(report, "X-WRONG-TOOL")["disagreement"] is None     # both say fail


def test_judge_reply_parsing(impl):
    parse = impl.judge.parse_judge_reply
    assert (parse('{"score": 5, "reason": "ok"}').score, parse('{"score": 5, "reason": "ok"}').passed) == (5, True)
    fenced = parse('Sure.\n```json\n{"score": 3, "reason": "partly"}\n```')
    assert fenced.score == 3 and not fenced.passed and fenced.reason == "partly"
    assert parse("Score: 4 - fine").score == 4
    for bad in ('{"score": 9}', '{"score": "five"}', '{"score": true}', "no idea", '{"score": 4.5}'):
        verdict = parse(bad)
        assert verdict.score is None and not verdict.passed and verdict.error, bad
    assert impl.judge.compare(True, parse("no idea")) == "judge_error"
    assert impl.judge.compare(True, parse('{"score": 2}')) == "judge_failed_code_passed"


# ---- the whole evaluation set ---------------------------------------------------------------------
@pytest.fixture(scope="module")
def full_report(impl, tmp_path_factory):
    """Your tickets.yaml, end to end: about a second per ticket (one store server each)."""
    return impl.run_eval.run_eval(out_dir=tmp_path_factory.mktemp("full"))


def test_full_eval_set(full_report):
    results, summary = full_report["results"], full_report["summary"]
    assert not [r["id"] for r in results if r["error"]], "some tickets did not run"
    for r in results:
        bug = r["planted_bug"]
        if bug is None:
            assert r["code_passed"], f"{r['id']} has no planted bug but failed {r['failed_checks']}"
        elif bug["caught_by"] == "code":
            assert not r["code_passed"] and r["diverged_at_step"], f"{r['id']}: the {bug['kind']} bug was not caught"
        else:
            assert r["code_passed"] and not r["judge"]["passed"], f"{r['id']}: only the judge should flag {bug['kind']}"
    assert summary["planted_bugs_caught_by_code"] == summary["planted_bugs_for_code"] and not summary["false_alarms"]
    assert any(d["kind"] == "judge_missed_failure" for d in summary["disagreements"])
    assert sum(c["tickets"] for c in summary["by_category"].values()) == summary["tickets"] == len(results)
    assert all(pathlib.Path(p).is_file() for p in full_report["files"])


# ---- obj4: the trace reader ----------------------------------------------------------------------
def test_trace_reader_shows_failing_step(impl, checked):
    report, runs, _ = checked
    text = impl.trace_reader.format_trace(runs["X-WRONG-AMOUNT"].agent, "X-WRONG-AMOUNT", mark_step=3)
    lines = text.splitlines()
    marked = [ln for ln in lines if ln.startswith(">>")]
    assert len(marked) == 1 and marked[0].startswith(">>Step 3") and "issue_refund" in marked[0]
    assert '"amount_cents": 2000' in marked[0] and "180 tokens" in marked[0]
    after = lines[lines.index(marked[0]) + 1]
    assert "result success" in after and '"refunded_cents": 2000' in after
    assert any(ln.lstrip().startswith("Step 4") and "final answer" in ln for ln in lines)
    assert any("Step 1" in ln and "get_order" in ln for ln in lines)
    assert "tokens in=600 out=120 total=720" in text                  # 4 model turns x (150 + 30)


def test_trace_cli_prints_spans(impl, tmp_path):
    """python -m <impl>.trace_reader <id> --spans, in its own process (OpenTelemetry state is global)."""
    tickets = tmp_path / "tickets.yaml"
    tickets.write_text(yaml.safe_dump([t for t in TEST_TICKETS if t["id"] == "X-WRONG-AMOUNT"]), encoding="utf-8")
    out = subprocess.run([sys.executable, "-m", f"{impl.name}.trace_reader", "X-WRONG-AMOUNT",
                          "--tickets", str(tickets), "--spans"],
                         cwd=LABS, capture_output=True, text=True, timeout=120)
    assert out.returncode == 0, out.stderr[-2000:]
    assert ">>Step 3" in out.stdout and "FAILED arguments at step 3" in out.stdout
    assert "execute_tool issue_refund  status=success" in out.stdout
    assert "invoke_agent" in out.stdout and "chat" in out.stdout


def test_run_eval_main_runs_offline(impl, tmp_path, monkeypatch, capsys):
    real_connect = socket.socket.connect

    def loopback_only(sock, address, *args):
        host = address[0] if isinstance(address, tuple) else str(address)
        if host not in {"127.0.0.1", "::1", "localhost"}:
            raise AssertionError(f"the offline lab tried to connect to {address!r}")
        return real_connect(sock, address, *args)

    monkeypatch.setattr(socket.socket, "connect", loopback_only)
    tickets = tmp_path / "tickets.yaml"
    tickets.write_text(yaml.safe_dump(TEST_TICKETS), encoding="utf-8")
    impl.run_eval.main(["--tickets", str(tickets), "--only", "X-GOOD", "X-WRONG-AMOUNT",
                        "--out", str(tmp_path / "build"), "--trace", "X-WRONG-AMOUNT"])
    out = capsys.readouterr().out
    assert "Code checks: 1/2 tickets passed" in out and ">>Step 3" in out
    assert (tmp_path / "build" / "eval-report.json").is_file()


# ---- the starter ------------------------------------------------------------------------------
def test_starter_imports_and_runs():
    """The starter is checkpoint 03 plus this module's files: everything imports, and its agent
    still answers over MCP."""
    starter = load_impl("starter")
    model = ScriptedModel([{"tool": "get_order", "input": {"order_id": "1042"}},
                           {"text": "Order 1042 shipped on Nov 28."}])
    with starter.store_client.connect_store_server() as client:
        agent = starter.support_agent.build_support_agent(model, tools=client.list_tools_sync())
        answer = agent("Where is my order 1042?")
    assert "shipped" in str(answer)
    results = [b["toolResult"] for m in agent.messages for b in m["content"] if "toolResult" in b]
    assert results[0]["status"] == "success" and results[0]["content"][0]["json"]["status"] == "shipped"
    assert starter.run_eval.load_tickets(starter.run_eval.DEFAULT_TICKETS)


@ci_only
def test_pristine_starter_shape():
    for name in ("support_agent.py", "stopping.py", "builtin_limits.py", "store_server.py",
                 "store_client.py", "faults.py", "__init__.py"):
        assert (LABS / "starter" / name).read_bytes() == (M03_SOLUTION / name).read_bytes(), \
            f"starter/{name} must be checkpoint 03 (module 3's solution), unchanged"
    text = {n: (LABS / "starter" / n).read_text(encoding="utf-8") for n in NEW_FILES}
    assert "TODO 01" in text["tickets.yaml"] and text["trajectory.py"].count("TODO 02") >= 1
    for todo in ("TODO 03a", "TODO 03b", "TODO 03c"):
        assert todo in text["trajectory.py"]
    assert "TODO 04" in text["judge.py"] and "TODO 05" in text["run_eval.py"] and "TODO 06" in text["trace_reader.py"]


@ci_only
def test_pristine_starter_fails_for_intended_reasons():
    starter = load_impl("starter")
    t = starter.trajectory
    with pytest.raises(AssertionError, match="missing categories"):
        check_eval_set(starter.run_eval.load_tickets(starter.run_eval.DEFAULT_TICKETS), t.expand_calls)
    traj = t.Trajectory(calls=[t.ToolCall(1, "get_order", {"order_id": "1042"}, "a", "success", {})])
    calls = t.expand_calls([{"tool": "get_order", "args": {"order_id": "1042"}}])
    for todo, call in [("TODO 02", lambda: t.extract_trajectory([])),
                       ("TODO 03a", lambda: t.check_tool_sequence(calls, traj)),
                       ("TODO 03b", lambda: t.check_arguments(calls, traj)),
                       ("TODO 03c", lambda: t.check_forbidden(["issue_refund"], traj)),
                       ("TODO 04", lambda: starter.judge.parse_judge_reply('{"score": 5}')),
                       ("TODO 05", lambda: starter.run_eval.summarize([])),
                       ("TODO 06", lambda: starter.trace_reader.format_trace(types.SimpleNamespace(messages=[])))]:
        with pytest.raises(NotImplementedError, match=todo):
            call()


# ---- security, content, live ---------------------------------------------------------------------
SECRET_PATTERNS = [
    re.compile(r"AKIA[0-9A-Z]{16}"),                           # AWS access key id
    re.compile(r"ASIA[0-9A-Z]{16}"),                           # AWS temporary key id
    re.compile(r"(?i)aws_secret_access_key\s*[=:]\s*\S{20,}"),
    re.compile(r"(?i)aws_session_token\s*[=:]\s*\S{20,}"),
    re.compile(r"sk-ant-[A-Za-z0-9_-]{10,}"),                  # Anthropic API key
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----"),
]


def test_no_hardcoded_secrets():
    files = [p for d in (LABS, MODULE_DIR / "tests") for p in d.rglob("*")
             if p.is_file() and p.suffix in {".py", ".md", ".yaml", ".yml", ".json", ".txt", ".cfg", ".ini"}]
    files += [MODULE_DIR / "content.md", MODULE_DIR / "module.yaml"]
    assert files
    for path in files:
        text = path.read_text(encoding="utf-8", errors="ignore")
        for pat in SECRET_PATTERNS:
            assert not pat.search(text), f"possible secret in {path.relative_to(MODULE_DIR)}: {pat.pattern}"


def test_content_md_matches_lab_files():
    content = (MODULE_DIR / "content.md").read_text(encoding="utf-8")
    if content.strip() in {"", "# placeholder"}:
        pytest.skip("content.md is still a placeholder")
    solution = "\n".join(p.read_text(encoding="utf-8").replace("\r\n", "\n")
                         for p in sorted((LABS / "solution").glob("*.*")) if p.suffix in {".py", ".yaml"})
    blocks = re.findall(r"```(?:python|yaml)\n(.*?)```", content.replace("\r\n", "\n"), flags=re.S)
    assert blocks, "content.md shows no python or yaml code"
    for block in blocks:
        assert block.strip() in solution, f"code in content.md is not in labs/solution:\n{block[:200]}"


@pytest.mark.skipif(os.environ.get("CNIT300_LIVE") != "1", reason="live Bedrock judge is opt-in (CNIT300_LIVE=1)")
def test_live_bedrock_judge(impl, checked):
    """Opt-in: a real Bedrock model judges the wrong-amount run. Ungraded: compare its score yourself.

    Only the judge is live; the agent's run is the offline one above, and no AWS resources are
    created. Sign in with your own AWS login (`aws login` or IAM Identity Center / `aws sso login`);
    never put access keys in a file or in this repo.

        CNIT300_LIVE=1
        CNIT300_BEDROCK_MODEL_ID=us.amazon.nova-micro-v1:0   (a low-cost inference profile)
        CNIT300_BEDROCK_REGION=us-east-1                     (optional; the default)

    IAM: bedrock:InvokeModelWithResponseStream on the inference profile and the foundation-model
    ARNs it routes to. Cost bound: one model call (Strands retries it only if Bedrock throttles),
    a prompt well under 2,000 tokens and at most 200 output tokens: a small fraction of a cent
    (https://aws.amazon.com/bedrock/pricing/).
    """
    model_id = os.environ.get("CNIT300_BEDROCK_MODEL_ID")
    if not model_id:
        pytest.skip("set CNIT300_BEDROCK_MODEL_ID to a model or inference profile enabled in your account")
    from strands.models import BedrockModel

    _, runs, _ = checked
    ticket = next(t for t in TEST_TICKETS if t["id"] == "X-WRONG-AMOUNT")
    model = BedrockModel(model_id=model_id, region_name=os.environ.get("CNIT300_BEDROCK_REGION", "us-east-1"),
                         max_tokens=200, temperature=0.0)
    verdict = impl.judge.judge_run(ticket, runs["X-WRONG-AMOUNT"].trajectory, model)
    print(f"live judge: score={verdict.score} reason={verdict.reason!r} error={verdict.error}")
    assert verdict.error is None, verdict.error
