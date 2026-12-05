"""Traceability gate: market evidence -> objective.

Research notes in research/ must be dated and sourced, and when course.yaml says
`traceability: required`, every objective must cite at least one signal that exists.
"""
import glob, pathlib, re

import pytest, yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
COURSE = ROOT / "course.yaml"
NOTES = sorted((ROOT / "research").glob("market-*.md"))
SIGNAL = re.compile(r"^### (S\d+):", re.M)
LINK = re.compile(r"\]\((https?://[^)\s]+)\)")


def _course():
    return yaml.safe_load(COURSE.read_text(encoding="utf-8")) if COURSE.exists() else {}


def _signals(note: pathlib.Path) -> dict[str, str]:
    """signal id -> its block of text"""
    text = note.read_text(encoding="utf-8")
    marks = list(SIGNAL.finditer(text))
    return {m.group(1): text[m.end():marks[i + 1].start() if i + 1 < len(marks) else len(text)]
            for i, m in enumerate(marks)}


@pytest.mark.parametrize("note", NOTES, ids=lambda p: p.stem)
def test_research_note_is_dated_and_sourced(note):
    text = note.read_text(encoding="utf-8")
    front = re.match(r"^---\n(.*?)\n---\n", text, re.S)
    assert front, "research note needs front matter (title, date, author)"
    meta = yaml.safe_load(front.group(1))
    assert {"title", "date", "author"} <= set(meta), "front matter needs title, date, author"
    signals = _signals(note)
    assert signals, "no signals (### S1: ...)"
    ids = SIGNAL.findall(text)
    assert len(ids) == len(set(ids)), "signal ids repeat"
    for sid, block in signals.items():
        assert LINK.search(block), f"{sid} has no source link"
        assert "Implication for the course" in block, f"{sid} has no implication"


def test_objectives_cite_existing_signals(module):
    if _course().get("traceability") != "required":
        pytest.skip("course.yaml does not require traceability")
    known = {f"{n.stem}#{sid}" for n in NOTES for sid in _signals(n)}
    for o in module["data"]["objectives"]:
        cited = o.get("evidence") or []
        assert cited, f"objective {o['id']} cites no market evidence"
        for ref in cited:
            assert ref in known, f"objective {o['id']} cites unknown signal {ref}"
