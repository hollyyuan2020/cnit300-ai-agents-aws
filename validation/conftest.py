import glob, os, pytest, yaml, pathlib
ROOT = pathlib.Path(__file__).resolve().parents[1]

def module_paths():
    return sorted(glob.glob(str(ROOT / "modules" / "*" / "module.yaml")))

@pytest.fixture(params=module_paths(), ids=lambda p: pathlib.Path(p).parent.name)
def module(request):
    with open(request.param) as f:
        data = yaml.safe_load(f)
    return {"path": request.param, "dir": os.path.dirname(request.param), "data": data}
