"""Copy shared/*.py over every same-named file in modules/*/labs/ (the lab copies).

    python -m shared.sync          # update copies
    python -m shared.sync --check  # exit 1 if any copy differs
"""
import pathlib, sys

ROOT = pathlib.Path(__file__).resolve().parents[1]


def main(argv=None) -> int:
    check = "--check" in (argv if argv is not None else sys.argv[1:])
    stale = 0
    for src in sorted((ROOT / "shared").glob("*.py")):
        if src.name in {"__init__.py", "sync.py"} or src.name.startswith("test_"):
            continue
        for dst in sorted((ROOT / "modules").glob(f"*/labs/**/{src.name}")):
            if dst.read_bytes() != src.read_bytes():
                stale += 1
                print(("STALE " if check else "updated ") + str(dst.relative_to(ROOT)))
                if not check:
                    dst.write_bytes(src.read_bytes())
    return 1 if check and stale else 0


if __name__ == "__main__":
    sys.exit(main())
