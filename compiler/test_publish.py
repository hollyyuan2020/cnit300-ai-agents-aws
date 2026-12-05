"""Tests for the release planner: which module versions get a GitHub Release, and the notes."""
import json, pathlib, shutil

from compiler import publish as pub

ROOT = pathlib.Path(__file__).resolve().parents[1]
from testkit import FIX                                    # sample modules (fixtures/)


def _repo(tmp_path, statuses):
    """A throwaway repo with copies of real modules, each given a status."""
    for name, status in statuses.items():
        dst = tmp_path / "modules" / name
        shutil.copytree(FIX / "modules" / name, dst, ignore=shutil.ignore_patterns("__pycache__"))
        y = dst / "module.yaml"
        text = y.read_text(encoding="utf-8")
        y.write_text(text.replace("status: approved", f"status: {status}", 1), encoding="utf-8")
    return tmp_path


def test_plan_releases_only_new_approved_versions(tmp_path):
    root = _repo(tmp_path, {"cnit381-w2-docker": "approved", "cnit381-w4-cicd": "approved",
                            "cnit381-w12-ai-agent": "draft"})
    w4_tag = pub.tag_for(root / "modules" / "cnit381-w4-cicd")
    rows = {r["module"]: r for r in pub.plan(root, tags={w4_tag})}
    w2 = rows["modules/cnit381-w2-docker"]
    assert w2["release"] and w2["tag"] == f"cnit381-w2-docker-v{w2['version']}"
    assert not rows["modules/cnit381-w4-cicd"]["release"]
    assert rows["modules/cnit381-w4-cicd"]["reason"] == "already released"
    assert not rows["modules/cnit381-w12-ai-agent"]["release"]
    assert rows["modules/cnit381-w12-ai-agent"]["reason"] == "status is draft"


def test_every_real_module_has_a_unique_tag():
    rows = pub.plan(FIX, tags=set())
    assert len({r["tag"] for r in rows}) == len(rows) >= 3


def test_changelog_entry_splits_on_versions_not_quoted_numbers():
    log = ("1.0.0 approved by X (PR #4, 2026-12-03). 0.1.0 initial ingest. Flask 3.0.0 -> 3.1.3 "
           "(CVE-1). Base image bumped.")
    assert pub.changelog_entry(log, "1.0.0") == "1.0.0 approved by X (PR #4, 2026-12-03)."
    assert pub.changelog_entry(log, "0.1.0").endswith("Base image bumped.")
    assert "Flask 3.0.0 -> 3.1.3" in pub.changelog_entry(log, "0.1.0")
    assert pub.changelog_entry(log, "2.0.0") == ""


def test_notes_for_w12_name_this_version_only():
    text = pub.notes(FIX / "modules" / "cnit381-w12-ai-agent")
    assert "Building an AI Network Agent" in text
    assert "### What changed" in text and "1.0.1 approved" in text
    assert "1.0.0 approved" not in text                    # older entries stay out
    assert "### Objectives" in text and "MCP tool server" in text
    assert "`cnit381.w9.ansible`" in text


def test_plan_json_lists_only_releases(monkeypatch, capsys):
    real_plan = pub.plan
    monkeypatch.setattr(pub, "plan", lambda *a, **k: real_plan(FIX, tags=set()))
    assert pub.main(["plan", "--json"]) == 0
    rows = json.loads(capsys.readouterr().out)
    assert rows and all(r["release"] for r in rows)
