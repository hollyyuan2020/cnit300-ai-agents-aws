# Status

## Ready
- Tooling from the curriculum-as-code pilot (CNIT 381): module schema, validation gates,
  `develop_module` and `run_quality_gates` (orchestrator), rubric eval, Word handout
  compiler, approval-gated GitHub Releases.
- Tooling tests run against frozen sample modules in `fixtures/modules/` (three CNIT 381
  labs), so they do not depend on this course's content.
- New for CNIT 300:
  - `market-analyst` agent: dated, sourced market signals in `research/`.
  - `sme-reviewer` agent: technical correctness, security, cost, and cleanup review.
  - Traceability gate (`validation/test_traceability.py`): research notes must be dated and
    sourced; every objective must cite a signal that exists (`course.yaml`:
    `traceability: required`).

## Next actions
1. Run the market scan: `market-analyst` writes `research/market-2026-12.md`.
2. Instructor reviews the scan: keep, cut, or change signals, with reasons (PR).
3. Course map: modules, objectives with evidence, prerequisites, and the three formats.
4. Instructor reviews the map (PR).
5. Build three modules in full: lessons, labs, offline tests (moto + simulated model),
   SME review, release.
6. Opt-in live check on the instructor's AWS account, with cleanup and a budget alert.
7. Turn on publishing: `publish` environment with a required reviewer, then the repo
   variable `PUBLISH_ENABLED=true`.
