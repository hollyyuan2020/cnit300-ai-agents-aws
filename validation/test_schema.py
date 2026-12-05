import json, pathlib, jsonschema
ROOT = pathlib.Path(__file__).resolve().parents[1]
SCHEMA = json.loads((ROOT / "schema" / "module.schema.json").read_text())

def test_schema_valid(module):
    jsonschema.validate(instance=module["data"], schema=SCHEMA)
