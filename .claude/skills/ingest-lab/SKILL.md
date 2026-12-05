---
name: ingest-lab
description: Convert an existing lab or lesson (PDF, docx, or HTML) into a standardized curriculum module (module.yaml + content.md + labs/ + tests/) that passes the schema and structural gates. Use when adding existing material to the curriculum repo.
---
# Ingest a lab into a module

Turn one existing lab/lesson into a module under `modules/<id>/`.

## Steps
1. Read the source file. Extract: title, the real learning objectives (rewrite them as
   measurable statements if they are vague), prerequisites, equipment/software, the
   steps, and the deliverables/assessments.
2. Create `modules/<course>-<short>/` and write:
   - `module.yaml` — fill every required field (see `schema/module.schema.json`). Give
     each objective an `assessed_by`. Set `status: draft`, `version: 0.1.0`,
     `provenance.generated_by: "ingest-lab skill"`.
   - `content.md` — the instructional content, following `templates/<type>.md`. Plain
     textbook style. Cover every objective.
   - `labs/` — any code the lab uses (as test targets).
   - `tests/` — pytest that proves the lab code parses/runs and contains no secret.
3. Run `make validate`. Fix until the schema and structural gates pass.
4. Hand to the `evaluator` subagent, then open a PR. Do not merge.

## Rules
- Never copy secrets/keys from the source into the module.
- Prefer rewriting weak objectives over preserving them verbatim.
- Keep ids stable and lowercase-dotted (e.g. `cnit381.w11.restconf`).
