# CLAUDE.md — CNIT 300: Building AI Agents on AWS (Curriculum as Code)

This repository is the source of truth for CNIT 300. The course is built from zero by AI
agents under instructor review: market research first, then a course map, then modules.
Published artifacts (Word handouts, releases) are compiled from this repo.

## Golden rules
1. **Human approval before merge.** Never merge to `main` or publish on your own.
   You prepare branches and pull-request text; the instructor approves them.
2. **No secrets in the repo.** Never write AWS access keys, API keys, passwords, or tokens
   into any module, lab, or config. Labs use the student's own AWS login (`aws login` or
   IAM Identity Center); CI uses mocks only. The security gate rejects secrets.
3. **Evidence first.** Every objective cites the market signal it answers
   (`evidence: ["market-YYYY-MM#S1"]`, see `research/README.md`). No evidence, no objective.
4. **Every module validates.** A module is not done until `make validate` passes and its
   lab tests pass offline (moto and simulated model responses, no AWS account, no cost).
5. **Every lab cleans up.** Each lab names every AWS resource it creates, bounds its cost,
   and ends with a cleanup step that removes it. Tests check the cleanup code exists.
6. **Bounded retries.** The revision loop retries at most `MAX_REVISIONS` (default 2) per
   module, then escalates to the instructor with the failing report.

## Pipeline
market scan (`research/`) -> instructor review -> course map (`course.yaml`) -> instructor
review -> module drafts -> `make validate` + lab tests -> SME review -> rubric eval -> PR ->
instructor approves -> CI publishes a release with the Word handout.

## A module
Each module is a folder under `modules/<id>/` containing:
- `module.yaml`  — the contract (validated against `schema/module.schema.json`)
- `content.md`   — the lesson (compiles to the Word handout)
- `labs/`        — the code students run (test targets)
- `tests/`       — pytest proving the lab code works, offline
- `sme-review.md` — the subject-matter review (written by `sme-reviewer`)

## Agents (Claude Code subagents, in `.claude/agents/`)
- `market-analyst` — what employers and AWS want now; dated, sourced signals in `research/`.
- `research-agent` — current docs and versions before technical content changes.
- `curriculum-architect` — objectives (with evidence), prerequisites, progression.
- `content-developer` — writes `content.md` from the objectives.
- `lab-engineer` — builds labs and their offline tests.
- `sme-reviewer` — technical correctness, security, cost, cleanup; reports, never edits.
- `evaluator` — runs the quality gates and writes the evaluation report.
Keep each agent's output inside its own area (`research/` or one module).

## Conventions
- Markdown content, YAML metadata. Plain, direct prose (textbook style).
- Objectives use measurable verbs, list how they are assessed (`assessed_by`), and cite
  evidence (`evidence`).
- Versions are semver. Bump on every approved change; update `changelog`.
- `fixtures/modules/` holds frozen sample modules for the tooling tests. They are not part
  of this course; do not edit them.
- Run `make validate` before any pull request.
