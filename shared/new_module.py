"""Create modules/<folder>/module.yaml from a module's entry in the approved course map.

    python -m shared.new_module cnit300.m02.agent-loop

Objectives are copied exactly (ids, statements, Bloom levels, assessments, evidence), so the
module starts traceable to the market scan. Refuses to overwrite an existing module.yaml.
"""
import datetime as dt, pathlib, sys

import yaml

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main(argv=None) -> int:
    mid = (argv if argv is not None else sys.argv[1:])[0]
    course = yaml.safe_load((ROOT / "course.yaml").read_text(encoding="utf-8"))
    entry = next(m for m in course["modules"] if m["id"] == mid)
    out = ROOT / "modules" / entry["folder"] / "module.yaml"
    if out.exists():
        sys.exit(f"{out} exists")
    doc = {
        "id": entry["id"],
        "title": entry["title"],
        "course": course["id"].upper(),
        "version": "0.1.0",
        "type": entry["type"],
        "status": "draft",
        "duration_min": int(entry["hours"] * 60),
        "authors": ["Holly Yuan"],
        "last_updated": dt.date.today().isoformat(),
        "prerequisites": entry.get("prerequisites") or [],
        "summary": entry["summary"],
        "starts_from": entry.get("starts_from", ""),
        "live_aws": bool(entry.get("live_aws")),
        "est_cost_usd": entry.get("est_cost_usd", 0),
        "outcomes": entry["outcomes"],
        "objectives": entry["objectives"],
        "content": "content.md",
        "rubric": "rubrics/lab.yaml" if entry["type"] != "reading" else "rubrics/reading.yaml",
        "software": ["Python 3.12", "strands-agents 1.69.0", "mcp 2.3.0"],
        "changelog": f"0.1.0 initial build from the approved course map (course.yaml {course['version']}).",
        "provenance": {"generated_by": "CNIT 300 agents (lab-engineer, content-developer, sme-reviewer)",
                       "reviewed_by": "pending"},
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(yaml.safe_dump(doc, sort_keys=False, allow_unicode=True, width=100), encoding="utf-8")
    print(out.relative_to(ROOT))
    return 0


if __name__ == "__main__":
    sys.exit(main())
