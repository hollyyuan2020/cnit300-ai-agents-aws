import os, pathlib, glob, yaml
ROOT = pathlib.Path(__file__).resolve().parents[1]

def _all_ids():
    ids = set()
    for p in glob.glob(str(ROOT / "modules" / "*" / "module.yaml")):
        ids.add(yaml.safe_load(open(p))["id"])
    return ids

def test_every_objective_has_assessment(module):
    for o in module["data"]["objectives"]:
        assert o.get("assessed_by"), f"objective {o['id']} has no assessment"

def test_prerequisites_resolve(module):
    ids = _all_ids()
    for pre in module["data"].get("prerequisites", []):
        assert pre in ids, f"unknown prerequisite: {pre}"

def test_content_file_exists(module):
    assert os.path.exists(os.path.join(module["dir"], module["data"]["content"]))

def test_assets_exist(module):
    for a in module["data"].get("assets", []):
        assert os.path.exists(os.path.join(module["dir"], a)), f"missing asset {a}"

def test_no_secret_in_content(module):
    text = open(os.path.join(module["dir"], module["data"]["content"])).read()
    assert "sk-ant-" not in text and "AKIA" not in text
