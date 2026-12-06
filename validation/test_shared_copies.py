"""Shared lab code stays identical: each module's labs/ copy of shared/*.py must match the
canonical file, so a fix in shared/ reaches every lab. Run `python -m shared.sync` to copy."""
import pathlib

import pytest

ROOT = pathlib.Path(__file__).resolve().parents[1]
SHARED = sorted(p for p in (ROOT / "shared").glob("*.py")
                if p.name not in {"__init__.py", "sync.py"} and not p.name.startswith("test_"))
COPIES = sorted(c for s in SHARED for c in (ROOT / "modules").glob(f"*/labs/**/{s.name}"))


@pytest.mark.parametrize("copy", COPIES, ids=lambda p: str(p.relative_to(ROOT / "modules")))
def test_lab_copy_matches_shared(copy):
    canonical = ROOT / "shared" / copy.name
    assert copy.read_bytes().replace(b"\r\n", b"\n") == canonical.read_bytes().replace(b"\r\n", b"\n"), \
        f"{copy} differs from shared/{copy.name}: run python -m shared.sync"
