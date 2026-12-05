"""Publish approved modules as GitHub Releases.

One release per module version: tag `<module-folder>-v<version>`, with the Word
handout attached. A module is published when its status is `approved` (or
`published`) and its tag does not exist yet, so every approved version bump on
main produces exactly one release and re-runs do nothing.

This script only plans and writes release notes; the release itself is created by
the `publish` job in .github/workflows/curriculum-ci.yml, which waits for a human
to approve the `publish` environment.

    python -m compiler.publish plan               # what would be released (reads git tags)
    python -m compiler.publish plan --json        # same, for CI
    python -m compiler.publish notes modules/cnit381-w2-docker   # release notes (Markdown)
"""
from __future__ import annotations

import argparse, json, pathlib, re, subprocess, sys

from compiler.build_docx import module_meta

ROOT = pathlib.Path(__file__).resolve().parents[1]
PUBLISHABLE = {"approved", "published"}
# An entry starts with its version at the very start or after a sentence ends, so a
# version quoted inside an entry ("Flask 3.0.0 -> 3.1.3") does not split it.
_VERSION_AT = re.compile(r"(?:^|(?<=[.)] ))(\d+\.\d+\.\d+) ")


def tag_for(module_dir: pathlib.Path, meta: dict | None = None) -> str:
    meta = meta or module_meta(module_dir)
    return f"{module_dir.name}-v{meta['version']}"


def existing_tags(root: pathlib.Path = ROOT) -> set[str]:
    out = subprocess.run(["git", "tag", "--list"], cwd=root, capture_output=True,
                         text=True, check=True).stdout
    return {t.strip() for t in out.splitlines() if t.strip()}


def module_dirs(root: pathlib.Path = ROOT) -> list[pathlib.Path]:
    return sorted(p for p in (root / "modules").iterdir() if (p / "module.yaml").exists())


def plan(root: pathlib.Path = ROOT, tags: set[str] | None = None) -> list[dict]:
    """Every module with its tag and whether it would be released now."""
    tags = existing_tags(root) if tags is None else tags
    rows = []
    for d in module_dirs(root):
        meta = module_meta(d)
        tag = tag_for(d, meta)
        if meta.get("status") not in PUBLISHABLE:
            reason = f"status is {meta.get('status')}"
        elif tag in tags:
            reason = "already released"
        else:
            reason = ""
        rows.append({"module": d.relative_to(root).as_posix(), "id": meta["id"],
                     "version": str(meta["version"]), "status": meta.get("status"),
                     "tag": tag, "release": not reason, "reason": reason or "new version"})
    return rows


def changelog_entry(changelog: str, version: str) -> str:
    """The changelog text for one version: from '<version> ' up to the next version."""
    text = re.sub(r"\s+", " ", changelog or "").strip()
    starts = [(m.group(1), m.start(1)) for m in _VERSION_AT.finditer(text)]
    for i, (v, pos) in enumerate(starts):
        if v == version:
            end = starts[i + 1][1] if i + 1 < len(starts) else len(text)
            return text[pos:end].strip()
    return ""


def notes(module_dir: pathlib.Path) -> str:
    meta = module_meta(module_dir)
    version = str(meta["version"])
    lines = [f"**{meta['title']}** · {meta.get('course', '')} {meta.get('type', '')}".rstrip(),
             "", f"Module `{meta['id']}`, version {version}"
             + (f", about {meta['duration_min']} minutes" if meta.get("duration_min") else "") + ".",
             ""]
    entry = changelog_entry(str(meta.get("changelog", "")), version)
    if entry:
        lines += ["### What changed", "", entry, ""]
    objectives = meta.get("objectives") or []
    if objectives:
        lines += ["### Objectives", ""] + [f"- {o['statement']}" for o in objectives] + [""]
    if meta.get("prerequisites"):
        lines += ["### Prerequisites", "", ", ".join(f"`{p}`" for p in meta["prerequisites"]), ""]
    lines += ["The attached Word handout is compiled from `content.md` at this tag."]
    return "\n".join(lines) + "\n"


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(prog="python -m compiler.publish", description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    p = sub.add_parser("plan", help="list modules and whether each would be released")
    p.add_argument("--json", action="store_true", help="only the modules to release, as a JSON list")
    n = sub.add_parser("notes", help="print release notes for one module")
    n.add_argument("module")
    args = ap.parse_args(argv)

    if args.cmd == "notes":
        sys.stdout.write(notes(pathlib.Path(args.module)))
        return 0
    rows = plan()
    if args.json:
        print(json.dumps([r for r in rows if r["release"]]))
        return 0
    for r in rows:
        mark = "RELEASE" if r["release"] else "skip   "
        print(f"{mark}  {r['tag']:<36} {r['reason']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
