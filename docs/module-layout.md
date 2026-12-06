# How a CNIT 300 module is laid out

Every module follows this layout, so students, tests, and agents always know where things are.

```
modules/cnit300-mNN-<name>/
  module.yaml          contract: objectives (with evidence + assessed_by), prerequisites, cost
  content.md           the lab handout students read (compiled to Word); lab style in
                       docs/stout-store-scenario.md
  labs/
    stout_store.py     copy of shared/stout_store.py   (never edit here: edit shared/, run
    sim_model.py       copy of shared/sim_model.py      python -m shared.sync)
    starter/           what students start from: the previous module's solution (the
                       checkpoint) plus this module's new files with clear TODOs
    solution/          the finished lab; it is the next module's starter
  tests/
    test_lab.py        proves labs/solution meets every objective's lab_tests.* item, offline;
                       also checks the starter runs and that code in content.md matches labs/
  sme-review.md        technical review by sme-reviewer
```

Rules:
- Labs run offline by default: the simulated store (`stout_store.py`) and the simulated model
  (`sim_model.py`, a `ScriptedModel` that replays model turns). A live run on Amazon Bedrock is
  optional and documented with its cost.
- Every `assessed_by` entry named `lab_tests.<name>` has a test function `test_<name>` in
  `tests/test_lab.py`.
- Code shown in `content.md` is copied from `labs/solution` (tests check this), so the handout
  and the code never drift.
- `labs/starter` and `labs/solution` are packages (same file names, relative imports). Tests
  put `labs/` on `sys.path` and import `solution.<file>` and `starter.<file>`; students run
  `python -m solution.<file>` (or `starter.<file>`) from `labs/`. Run tests with
  `python -m pytest tests -q` from the module folder.
- Pin versions in `requirements.txt` at the repo root (Strands Agents, MCP).
