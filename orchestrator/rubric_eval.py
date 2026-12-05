"""Rubric-based LLM evaluation (gate: instructional_quality).

Scores one module against its rubric in rubrics/ with Claude and writes
modules/<id>/rubric-eval.json. A module passes when every criterion scores at or
above the rubric's pass_threshold.

    python -m orchestrator.rubric_eval modules/cnit381-w2-docker
    python -m orchestrator.rubric_eval --all
    python -m orchestrator.rubric_eval modules/cnit381-w2-docker --dry-run   # no API call

Needs ANTHROPIC_API_KEY (or an `ant auth login` profile) for a real run.
Exit code: 0 all passed, 1 a module failed, 2 an error (bad rubric, refusal, API error).
"""
from __future__ import annotations

import argparse, datetime, json, os, pathlib, sys
from typing import List

import yaml
from pydantic import BaseModel, Field

ROOT = pathlib.Path(__file__).resolve().parents[1]
RUBRICS = ROOT / "rubrics"
MODULES = ROOT / "modules"
REPORT_NAME = "rubric-eval.json"

DEFAULT_MODEL = os.environ.get("RUBRIC_MODEL", "claude-opus-5-5")
EFFORT = "high"                       # grading is judgment work; Opus 5.5 defaults to medium
MAX_TOKENS = 16000
LAB_SUFFIXES = {".py", ".yml", ".yaml", ".j2", ".txt", ".ini", ".cfg", ".md", ".sh", ".json", ""}
MAX_LAB_FILE_CHARS = 20000            # one oversized file shouldn't crowd out the content

SYSTEM = (
    "You are a curriculum reviewer for a university technical course. You score one "
    "module against a rubric. Judge only what is in the module text you are given; do not "
    "assume material that is not there. For each criterion, quote the specific passages "
    "that justify the score (short exact quotes), explain the score in two to four "
    "sentences, and when the score is below the top of the scale, give one concrete fix. "
    "Score strictly: the top score means a reviewer would change nothing for that "
    "criterion. Use the whole scale."
)


class CriterionScore(BaseModel):
    criterion_id: str
    score: int
    evidence: List[str] = Field(description="Short exact quotes from the module that support the score")
    rationale: str
    suggested_fix: str = Field(description="One concrete change, or an empty string at the top score")


class RubricResult(BaseModel):
    scores: List[CriterionScore]
    summary: str


class EvalError(Exception):
    """The eval could not produce a trustworthy result (not the same as a failing score)."""


# ---------------- inputs ----------------
def load_module(module_dir: pathlib.Path) -> dict:
    data = yaml.safe_load((module_dir / "module.yaml").read_text(encoding="utf-8"))
    data["_dir"] = module_dir
    return data


def rubric_for(module: dict) -> dict:
    name = module.get("rubric") or module.get("validation", {}).get("pedagogical", {}).get("rubric")
    if not name:
        name = f"{module['type']}.yaml"
    path = RUBRICS / name
    if not path.exists():
        raise EvalError(f"rubric {name} not found in {RUBRICS}")
    rubric = yaml.safe_load(path.read_text(encoding="utf-8"))
    rubric["_file"] = name
    return rubric


def lab_files(module_dir: pathlib.Path) -> list[tuple[str, str]]:
    labs = module_dir / "labs"
    out = []
    if labs.is_dir():
        for p in sorted(labs.rglob("*")):
            if p.is_file() and "__pycache__" not in p.parts and p.suffix in LAB_SUFFIXES:
                text = p.read_text(encoding="utf-8", errors="replace")
                if len(text) > MAX_LAB_FILE_CHARS:
                    text = text[:MAX_LAB_FILE_CHARS] + "\n[... file truncated for the review ...]"
                out.append((p.relative_to(module_dir).as_posix(), text))
    return out


def build_prompt(module: dict, rubric: dict) -> str:
    lo, hi = rubric["scale"][0], rubric["scale"][-1]
    criteria = "\n".join(f'- {c["id"]}: {c["prompt"]}' for c in rubric["criteria"])
    objectives = "\n".join(
        f'- {o["id"]} ({o.get("bloom", "?")}): {o["statement"]}  [assessed by: {", ".join(o["assessed_by"])}]'
        for o in module["objectives"])
    deliverables = "\n".join(f"- {d}" for d in module.get("deliverables", [])) or "- (none listed)"
    prereqs = ", ".join(module.get("prerequisites", [])) or "none"
    content = (module["_dir"] / module["content"]).read_text(encoding="utf-8")
    labs = "\n\n".join(f'<lab_file path="{path}">\n{text}\n</lab_file>'
                       for path, text in lab_files(module["_dir"])) or "(no lab files)"
    return f"""Score this module against the rubric "{rubric['name']}".

Scale: integers {lo} (reject) to {hi} (excellent). Return exactly one score for each criterion id below, in this order.

<rubric_criteria>
{criteria}
</rubric_criteria>

<module_metadata>
id: {module['id']}
title: {module['title']}
course: {module['course']}
type: {module['type']}
stated duration: {module.get('duration_min', '?')} minutes
prerequisites: {prereqs}
objectives:
{objectives}
deliverables:
{deliverables}
</module_metadata>

<content_md>
{content}
</content_md>

<lab_files>
{labs}
</lab_files>"""


# ---------------- the call ----------------
def call_model(prompt: str, model: str, client=None):
    """One structured-output request. Returns (RubricResult, response)."""
    import anthropic
    if client is None:
        client = anthropic.Anthropic()
    try:
        resp = client.beta.messages.parse(
            model=model,
            max_tokens=MAX_TOKENS,
            system=SYSTEM,
            output_config={"effort": EFFORT},
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",          # on a safety refusal, the API retries on a fallback model
            messages=[{"role": "user", "content": prompt}],
            output_format=RubricResult,
        )
    except anthropic.AuthenticationError:
        raise EvalError("authentication failed: set ANTHROPIC_API_KEY (or run `ant auth login`)")
    except anthropic.APIStatusError as e:
        raise EvalError(f"API error {e.status_code}: {e.message}")
    except anthropic.APIConnectionError as e:
        raise EvalError(f"could not reach the API: {e}")
    if resp.stop_reason == "refusal":
        raise EvalError(f"model refused the review (stop_details: {getattr(resp, 'stop_details', None)})")
    if resp.stop_reason == "max_tokens":
        raise EvalError("response hit max_tokens before the scores were complete")
    if resp.parsed_output is None:
        raise EvalError(f"no structured output (stop_reason: {resp.stop_reason})")
    return resp.parsed_output, resp


def check_result(result: RubricResult, rubric: dict) -> None:
    """Every rubric criterion scored exactly once, on the rubric's scale."""
    wanted = [c["id"] for c in rubric["criteria"]]
    got = [s.criterion_id for s in result.scores]
    if sorted(got) != sorted(wanted):
        raise EvalError(f"criteria mismatch: rubric has {wanted}, model returned {got}")
    lo, hi = rubric["scale"][0], rubric["scale"][-1]
    bad = [s.criterion_id for s in result.scores if not lo <= s.score <= hi]
    if bad:
        raise EvalError(f"scores outside {lo}-{hi} for {bad}")


# ---------------- one module ----------------
def evaluate(module_dir: pathlib.Path, model: str = DEFAULT_MODEL, client=None, write: bool = True) -> dict:
    module = load_module(module_dir)
    rubric = rubric_for(module)
    result, resp = call_model(build_prompt(module, rubric), model, client)
    check_result(result, rubric)
    threshold = rubric["pass_threshold"]
    order = {c["id"]: i for i, c in enumerate(rubric["criteria"])}
    scores = sorted(result.scores, key=lambda s: order[s.criterion_id])
    usage = getattr(resp, "usage", None)
    report = {
        "module": module["id"],
        "module_version": module["version"],
        "rubric": rubric["_file"],
        "pass_threshold": threshold,
        "passed": all(s.score >= threshold for s in scores),
        "failing_criteria": [s.criterion_id for s in scores if s.score < threshold],
        "scores": [s.model_dump() for s in scores],
        "summary": result.summary,
        "model_requested": model,
        "model_served": getattr(resp, "model", model),     # differs if a fallback answered
        "effort": EFFORT,
        "request_id": getattr(resp, "_request_id", None),
        "usage": {"input_tokens": getattr(usage, "input_tokens", None),
                  "output_tokens": getattr(usage, "output_tokens", None)},
        "evaluated_at": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    }
    if write:
        (module_dir / REPORT_NAME).write_text(json.dumps(report, indent=2, ensure_ascii=False) + "\n",
                                              encoding="utf-8")
    return report


def print_report(r: dict) -> None:
    mark = "PASS" if r["passed"] else "FAIL"
    print(f"{mark}  {r['module']} {r['module_version']}  ({r['rubric']}, threshold {r['pass_threshold']}, "
          f"model {r['model_served']})")
    for s in r["scores"]:
        flag = "  " if s["score"] >= r["pass_threshold"] else "!!"
        print(f"  {flag} {s['criterion_id']:<24} {s['score']}  {s['rationale']}")
        if s["score"] < r["pass_threshold"] and s["suggested_fix"]:
            print(f"       fix: {s['suggested_fix']}")
    print(f"  summary: {r['summary']}")


# ---------------- CLI ----------------
def main(argv=None, client=None) -> int:
    ap = argparse.ArgumentParser(description="Score modules against rubrics/ with Claude.")
    ap.add_argument("modules", nargs="*", help="module folders, e.g. modules/cnit381-w2-docker")
    ap.add_argument("--all", action="store_true", help="evaluate every folder under modules/")
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--dry-run", action="store_true", help="build the prompt and report its size; no API call")
    args = ap.parse_args(argv)

    dirs = sorted(p for p in MODULES.iterdir() if (p / "module.yaml").exists()) if args.all \
        else [pathlib.Path(m).resolve() for m in args.modules]
    if not dirs:
        ap.error("give one or more module folders, or --all")

    code = 0
    for d in dirs:
        try:
            if args.dry_run:
                module = load_module(d)
                rubric = rubric_for(module)
                prompt = build_prompt(module, rubric)
                print(f"DRY RUN {module['id']}: rubric {rubric['_file']}, {len(rubric['criteria'])} criteria, "
                      f"prompt {len(prompt):,} chars (~{len(prompt) // 4:,} tokens), model {args.model}")
                continue
            report = evaluate(d, args.model, client)
            print_report(report)
            if not report["passed"]:
                code = max(code, 1)
        except EvalError as e:
            print(f"ERROR {d.name}: {e}", file=sys.stderr)
            code = 2
    return code


if __name__ == "__main__":
    sys.exit(main())
