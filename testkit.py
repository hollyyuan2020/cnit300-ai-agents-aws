"""Test support for the tooling (compiler/, orchestrator/).

The tooling tests need real modules to work on. This course's own modules change as
the course is built, so the tests run against frozen sample modules in fixtures/modules
(three CNIT 381 labs from the curriculum-as-code pilot). `FIX` is a throwaway repo laid
out like this one: the validation gates, schema, and rubrics, plus the sample modules
under modules/. Tests read and build from it, never from the course itself.
"""
import atexit, pathlib, shutil, tempfile

ROOT = pathlib.Path(__file__).resolve().parent
SAMPLES = ROOT / "fixtures" / "modules"
_COPY_DIRS = ["validation", "schema", "rubrics", "gates", "templates"]
_COPY_FILES = ["pytest.ini", ".gitignore"]
_ign = shutil.ignore_patterns("__pycache__", ".pytest_cache", "*.pyc", "rubric-eval.json")


def _build() -> pathlib.Path:
    tmp = pathlib.Path(tempfile.mkdtemp(prefix="cac-fixture-"))
    atexit.register(shutil.rmtree, tmp, True)
    for d in _COPY_DIRS:
        shutil.copytree(ROOT / d, tmp / d, ignore=_ign)
    for f in _COPY_FILES:
        shutil.copy2(ROOT / f, tmp / f)
    shutil.copytree(SAMPLES, tmp / "modules", ignore=_ign)
    return tmp


FIX = _build()
