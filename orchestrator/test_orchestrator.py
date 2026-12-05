"""Offline tests for run_quality_gates. A fake client stands in for the rubric API."""
import json, pathlib, shutil

import pytest

from orchestrator import orchestrator as orch
from orchestrator.test_rubric_eval import FakeClient, _result

ROOT = pathlib.Path(__file__).resolve().parents[1]
from testkit import FIX                                    # sample modules (fixtures/)
W2 = FIX / "modules" / "cnit381-w2-docker"


class RaisingClient:
    """The SDK raises before sending a request when no API key is configured."""
    def __init__(self, exc):
        def parse(**kw):
            raise exc
        from types import SimpleNamespace as NS
        self.beta = NS(messages=NS(parse=parse))


def _gates(**kw):
    return orch.run_quality_gates(W2, write_rubric_report=False, **kw)


def test_all_gates_pass():
    client = FakeClient(_result([4, 4, 4, 4, 4]))
    r = _gates(client=client)
    assert r["passed"] and r["complete"] and r["failing"] == []
    assert [g["status"] for g in r["gates"].values()] == ["passed"] * 3
    assert r["gates"]["instructional_quality"]["report"]["module"] == "cnit381.w2.docker"
    assert len(client.calls) == 1


def test_low_rubric_score_fails_the_module():
    r = _gates(client=FakeClient(_result([4, 1, 4, 4, 4])))
    assert not r["passed"] and r["failing"] == ["instructional_quality"]
    assert r["gates"]["instructional_quality"]["status"] == "failed"
    assert r["gates"]["instructional_quality"]["failing_criteria"]


def test_no_rubric_skips_without_calling_the_api():
    client = FakeClient(_result([4, 4, 4, 4, 4]))
    r = _gates(rubric=False, client=client)
    assert r["passed"] and not r["complete"]
    assert r["gates"]["instructional_quality"]["status"] == "skipped"
    assert client.calls == []


def test_failing_lab_tests_block_the_paid_rubric(monkeypatch):
    real = orch._pytest
    def fake(args, cwd):
        return (1, "FAILED tests/test_lab.py::test_x - boom") if args[0] == "tests/" else real(args, cwd)
    monkeypatch.setattr(orch, "_pytest", fake)
    client = FakeClient(_result([4, 4, 4, 4, 4]))
    r = _gates(client=client)
    assert not r["passed"] and r["failing"] == ["lab_tests", "instructional_quality"]
    assert r["gates"]["lab_tests"]["status"] == "failed"
    assert "boom" in r["gates"]["lab_tests"]["output"]
    assert r["gates"]["instructional_quality"]["status"] == "not_run"
    assert client.calls == []


def test_rubric_refusal_is_an_error_not_a_crash():
    r = _gates(client=FakeClient(None, stop_reason="refusal"))
    g = r["gates"]["instructional_quality"]
    assert not r["passed"] and g["status"] == "error" and "refused" in g["detail"]


def test_missing_api_key_is_an_error_not_a_crash():
    r = _gates(client=RaisingClient(TypeError("Could not resolve authentication method")))
    g = r["gates"]["instructional_quality"]
    assert g["status"] == "error" and "authentication" in g["detail"]


def test_module_outside_modules_dir_fails_schema_gate(tmp_path):
    """The schema filter matches the folder name exactly; an unknown module must not pass silently."""
    dst = tmp_path / "cnit381-zz-not-in-repo"
    shutil.copytree(W2, dst, ignore=shutil.ignore_patterns("__pycache__"))
    r = orch.run_quality_gates(dst, rubric=False)
    assert r["gates"]["schema_structure"]["status"] == "failed"
    assert r["gates"]["schema_structure"]["detail"] == "no tests were collected"
    assert not r["passed"]


def test_cli_no_rubric_json(capsys):
    code = orch.main(["gates", str(W2), "--no-rubric", "--json"])
    out = json.loads(capsys.readouterr().out)
    assert code == 0 and out[0]["module"] == "cnit381.w2.docker" and out[0]["complete"] is False


def test_cli_reports_failure_exit_code(monkeypatch, capsys):
    monkeypatch.setattr(orch, "_pytest", lambda args, cwd: (1, "FAILED"))
    code = orch.main(["gates", str(W2), "--no-rubric"])
    assert code == 1 and "FAIL" in capsys.readouterr().out
