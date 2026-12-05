"""Course map gate: course.yaml's outcomes, module library, and formats hang together.

- every outcome and planned objective cites a market signal that exists;
- module ids are unique; prerequisites name modules in the map;
- each format lists known modules, in an order where prerequisites come first;
- three modules are marked build_first; live AWS modules state a cost.
Skips until the map exists (course.yaml has no `modules`).
"""
import pathlib, re

import pytest, yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]
COURSE = ROOT / "course.yaml"
SIGNAL = re.compile(r"^### (S\d+):", re.M)
BLOOM = {"remember", "understand", "apply", "analyze", "evaluate", "create"}


def _course():
    return yaml.safe_load(COURSE.read_text(encoding="utf-8")) if COURSE.exists() else {}


C = _course()
pytestmark = pytest.mark.skipif(not C.get("modules"), reason="course map not written yet")


def _known_signals():
    out = set()
    for note in (ROOT / "research").glob("market-*.md"):
        out |= {f"{note.stem}#{s}" for s in SIGNAL.findall(note.read_text(encoding="utf-8"))}
    return out


def _cites(item, what, known):
    cited = item.get("evidence") or []
    assert cited, f"{what} cites no evidence"
    for ref in cited:
        assert ref in known, f"{what} cites unknown signal {ref}"


def test_outcomes_are_evidenced():
    known = _known_signals()
    outcomes = C.get("outcomes") or []
    assert 5 <= len(outcomes) <= 8, "5-8 course outcomes"
    assert len({o["id"] for o in outcomes}) == len(outcomes)
    for o in outcomes:
        _cites(o, o["id"], known)


def test_modules_are_well_formed():
    known = _known_signals()
    outcome_ids = {o["id"] for o in C.get("outcomes") or []}
    mods = C["modules"]
    ids = [m["id"] for m in mods]
    assert len(ids) == len(set(ids)), "module ids repeat"
    for m in mods:
        assert re.fullmatch(r"cnit300\.[a-z0-9.-]+", m["id"]), m["id"]
        assert m["folder"] == m["id"].replace(".", "-"), f"{m['id']}: folder should be {m['id'].replace('.', '-')}"
        assert m["type"] in {"lab", "reading", "project"}
        for p in m.get("prerequisites") or []:
            assert p in ids, f"{m['id']}: unknown prerequisite {p}"
        assert m.get("outcomes") and set(m["outcomes"]) <= outcome_ids, f"{m['id']}: outcomes"
        assert m.get("objectives"), f"{m['id']}: no objectives"
        for i, o in enumerate(m["objectives"], 1):
            assert o["bloom"] in BLOOM
            _cites(o, f"{m['id']} objective {i}", known)
        if m.get("live_aws"):
            assert isinstance(m.get("est_cost_usd"), (int, float)), f"{m['id']}: live AWS needs est_cost_usd"
    assert sum(1 for m in mods if m.get("build_first")) == 3, "mark exactly three build_first modules"
    # every outcome is taught somewhere
    taught = {o for m in mods for o in m["outcomes"]}
    assert outcome_ids <= taught, f"outcomes no module teaches: {outcome_ids - taught}"


@pytest.mark.parametrize("fmt", ["semester", "ten-week", "workshop"])
def test_format_order_respects_prerequisites(fmt):
    mods = {m["id"]: m for m in C["modules"]}
    order = C["formats"][fmt]["modules"]
    assert order, f"{fmt} is empty"
    seen = set()
    for mid in order:
        assert mid in mods, f"{fmt}: unknown module {mid}"
        missing = set(mods[mid].get("prerequisites") or []) - seen
        assert not missing, f"{fmt}: {mid} comes before its prerequisites {missing}"
        seen.add(mid)
