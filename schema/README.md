# Module schema

`module.yaml` is the contract for every module, validated against `module.schema.json`.

Key fields:
- `id` — stable, lowercase, dotted (e.g. `cnit381.w11.restconf`).
- `version` — semver; bump on every approved change.
- `status` — draft -> in-review -> approved -> published.
- `objectives[]` — each has a measurable `statement`, a `bloom` level, and
  `assessed_by` (one or more assessment handles). The structural gate fails if any
  objective has no assessment.
- `skills[]` — cross-course tags. The long-term payoff: modules compose across
  CNIT 381 / CYBR 402 / CNIT 445 by shared skills, and you can ask "what breaks if
  IOS XE changes."
- `standards[]` — framework alignment (e.g. NICE, NICCS, CAE knowledge units).
- `validation` — how this module is tested (technical commands, structural checks,
  pedagogical rubric).
- `provenance` — which agent generated it, which human reviewed it.
