"""Offline tests for the rubric-eval runner. A fake client stands in for the API."""
import json, pathlib, shutil
from types import SimpleNamespace as NS
import pytest
import yaml

from orchestrator import rubric_eval as re_
from orchestrator.rubric_eval import CriterionScore, EvalError, RubricResult

ROOT = pathlib.Path(__file__).resolve().parents[1]
from testkit import FIX                                    # sample modules (fixtures/)
LAB_IDS = [c["id"] for c in yaml.safe_load((ROOT / "rubrics" / "lab.yaml").read_text())["criteria"]]


def _result(scores, ids=LAB_IDS):
    return RubricResult(summary="ok", scores=[
        CriterionScore(criterion_id=i, score=s, evidence=["quote"], rationale="why",
                       suggested_fix="" if s == 4 else "do this") for i, s in zip(ids, scores)])


class FakeClient:
    def __init__(self, parsed, stop_reason="end_turn", model="claude-opus-5-5"):
        self.calls = []
        resp = NS(parsed_output=parsed, stop_reason=stop_reason, model=model,
                  usage=NS(input_tokens=1000, output_tokens=200), _request_id="req_test")
        self.beta = NS(messages=NS(parse=lambda **kw: self.calls.append(kw) or resp))


@pytest.fixture
def module_dir(tmp_path):
    """A copy of a real module, so the runner writes its report outside the repo."""
    dst = tmp_path / "cnit381-w2-docker"
    shutil.copytree(FIX / "modules" / "cnit381-w2-docker", dst,
                    ignore=shutil.ignore_patterns("__pycache__", "rubric-eval.json"))
    return dst


def test_prompt_contains_rubric_metadata_content_and_labs(module_dir):
    module = re_.load_module(module_dir)
    prompt = re_.build_prompt(module, re_.rubric_for(module))
    for cid in LAB_IDS:
        assert f"- {cid}:" in prompt
    assert "stated duration: 75 minutes" in prompt
    assert "Install Docker Desktop" in prompt                     # an objective
    assert (module_dir / "content.md").read_text(encoding="utf-8") in prompt
    assert '<lab_file path="labs/app.py">' in prompt and '<lab_file path="labs/Dockerfile">' in prompt


def test_every_module_has_a_rubric_and_builds_a_prompt():
    for d in sorted(p for p in (FIX / "modules").iterdir() if (p / "module.yaml").exists()):
        module = re_.load_module(d)
        assert re_.build_prompt(module, re_.rubric_for(module))


def test_request_uses_opus_high_effort_structured_output_and_fallbacks(module_dir):
    client = FakeClient(_result([4, 3, 3, 4, 3]))
    re_.evaluate(module_dir, client=client)
    kw = client.calls[0]
    assert kw["model"] == "claude-opus-5-5"
    assert kw["output_config"] == {"effort": "high"}
    assert kw["output_format"] is RubricResult
    assert kw["fallbacks"] == "default" and kw["betas"] == ["server-side-fallback-2026-07-01"]
    assert "temperature" not in kw and "thinking" not in kw       # both rejected on Opus 5.5


def test_pass_writes_report(module_dir):
    report = re_.evaluate(module_dir, client=FakeClient(_result([4, 3, 3, 4, 3])))
    assert report["passed"] is True and report["failing_criteria"] == []
    saved = json.loads((module_dir / "rubric-eval.json").read_text(encoding="utf-8"))
    assert saved["module"] == "cnit381.w2.docker" and saved["rubric"] == "lab.yaml"
    assert [s["criterion_id"] for s in saved["scores"]] == LAB_IDS
    assert saved["request_id"] == "req_test" and saved["usage"]["input_tokens"] == 1000


def test_score_below_threshold_fails(module_dir):
    report = re_.evaluate(module_dir, client=FakeClient(_result([4, 2, 3, 4, 3])))
    assert report["passed"] is False and report["failing_criteria"] == ["steps_reproducible"]


def test_scores_are_reported_in_rubric_order(module_dir):
    shuffled = _result([3, 4, 3, 4, 3], ids=list(reversed(LAB_IDS)))
    report = re_.evaluate(module_dir, client=FakeClient(shuffled))
    assert [s["criterion_id"] for s in report["scores"]] == LAB_IDS


@pytest.mark.parametrize("bad", [
    _result([4, 4, 4, 4], ids=LAB_IDS[:4]),                         # a criterion missing
    _result([4, 4, 4, 4, 4], ids=LAB_IDS[:4] + ["made_up"]),        # an unknown criterion
    _result([4, 4, 4, 4, 5]),                                       # off the 1-4 scale
    _result([0, 4, 4, 4, 4]),
])
def test_malformed_result_is_an_error_not_a_score(module_dir, bad):
    with pytest.raises(EvalError):
        re_.evaluate(module_dir, client=FakeClient(bad))
    assert not (module_dir / "rubric-eval.json").exists()


@pytest.mark.parametrize("stop", ["refusal", "max_tokens"])
def test_refusal_or_truncation_is_an_error(module_dir, stop):
    with pytest.raises(EvalError):
        re_.evaluate(module_dir, client=FakeClient(_result([4] * 5), stop_reason=stop))


def test_report_records_fallback_model(module_dir):
    report = re_.evaluate(module_dir, client=FakeClient(_result([4] * 5), model="claude-opus-4-8"))
    assert report["model_requested"] == "claude-opus-5-5" and report["model_served"] == "claude-opus-4-8"


def test_missing_rubric_is_an_error(module_dir):
    data = yaml.safe_load((module_dir / "module.yaml").read_text(encoding="utf-8"))
    data["rubric"] = "nope.yaml"
    data["validation"]["pedagogical"]["rubric"] = "nope.yaml"
    (module_dir / "module.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
    with pytest.raises(EvalError, match="nope.yaml"):
        re_.evaluate(module_dir, client=FakeClient(_result([4] * 5)))


def test_cli_exit_codes(module_dir, capsys):
    assert re_.main([str(module_dir)], client=FakeClient(_result([4] * 5))) == 0
    assert re_.main([str(module_dir)], client=FakeClient(_result([1, 4, 4, 4, 4]))) == 1
    assert re_.main([str(module_dir)], client=FakeClient(_result([4] * 5), stop_reason="refusal")) == 2
    out = capsys.readouterr().out
    assert "PASS  cnit381.w2.docker" in out and "!! objectives_measurable" in out


def test_dry_run_makes_no_call(module_dir, capsys):
    client = FakeClient(_result([4] * 5))
    assert re_.main([str(module_dir), "--dry-run"], client=client) == 0
    assert client.calls == [] and "DRY RUN cnit381.w2.docker" in capsys.readouterr().out
