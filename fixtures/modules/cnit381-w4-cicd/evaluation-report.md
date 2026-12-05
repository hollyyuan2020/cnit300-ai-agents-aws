# Evaluation report: modules/cnit381-w4-cicd (id cnit381.w4.cicd, v0.1.0, draft)

> Produced by the `evaluator` subagent, **revision 2 of 2** (`max_revisions: 2`), on
> 2026-11-29 against HEAD `a786929` on branch `module/cnit381-w03-cicd`. This run executed
> the tests itself (results below). It supersedes the revision-1 report (FAIL) and its
> addendum. The evaluator did not edit any module content, tests or config.

**Verdict: PASS.** All six gates pass, and every rubric criterion scores at or above the
threshold of 3. Every revision-1 issue is resolved, was settled by a reviewer decision,
or is out of scope (issue 14). There are no REQUIRED fixes at module level. The items
below are recommendations and notes. Golden rule 1 still applies: a person must approve
the PR before merge, and on approval bump the version, set `provenance.reviewed_by`, and
update `changelog`.

## Test evidence (run by the evaluator, Windows, `.\.venv\Scripts\python.exe`)

| Command | Result |
|---|---|
| `python -m pytest validation/ -q` (what `make validate` runs) | 18 passed |
| `python -m pytest -q` (repo root: validation + all module tests) | 38 passed, 2 skipped |
| `python -m pytest modules/cnit381-w4-cicd/tests -v -rs` | 14 passed, 1 skipped (`test_docker_build_and_run`: "set RUN_DOCKER=1") |
| `RUN_DOCKER=1 python -m pytest modules/cnit381-w4-cicd/tests -q -k docker` | 3 passed, 12 deselected (real `docker build` + `docker run` on `python:3.11-slim`) |

The other repo-wide skip is the w11 on-device test (`RUN_DEVICE=1`), which is not part of
this module. Installed versions in the venv: Jinja2 3.1.6, PyYAML 6.0.4. The Docker build
installed both pins from `labs/requirements.txt` without error.

## Gate table

| Gate | Result | Evidence |
|---|---|---|
| 1. technical_accuracy | PASS (with note) | Jinja2 is pinned to 3.1.6, which fixes CVE-2024-56201, CVE-2024-56326 and CVE-2025-27516. PyYAML is pinned to 6.0.4. Both pins exist and install: they are in the venv and the Docker build succeeded. The workflow uses `actions/setup-python@v7` with Python 3.11, the same as `FROM python:3.11-slim`, and `actions/checkout@v7` / `actions/upload-artifact@v7`. `test_generates_expected_configs` confirms the rendered `r1.cfg` matches the listing in Part 2. `test_duplicate_ip_fails_the_run` confirms the exact error text in Part 6 and that `configs/` is not created, which matches "no artifact is produced". In Part 4, `git add .` runs from `config-pipeline/`, so the subfolder `.gitignore` correctly excludes `venv/` and `configs/`. Note: the action major versions (v7) and the changelog's claim about the ubuntu-latest image rely on the research-agent's verification. The evaluator had no live docs access and did not check them independently. |
| 2. executable_lab_testing | PASS | All offline module tests pass (14). The Docker test, skipped by default with a documented reason, passed when run with `RUN_DOCKER=1`. `curriculum-ci.yml` runs `cd modules/cnit381-w4-cicd && python -m pytest tests/ -q` (path updated for the rename). `test_content_md_matches_lab_files` passes for all six embedded files, so content.md and `labs/` agree. |
| 3. instructional_quality | PASS | Rubric scores 4/3/3/3/4. Nothing is below the threshold of 3 (table below). |
| 4. assessment_alignment | PASS (with notes) | All 5 objectives have a non-empty `assessed_by`, and each has student-produced evidence. obj1 and obj4: Screenshot 2. obj3: Screenshot 1 (merged PR). obj5: Screenshot 3 (fail-then-pass). obj2: an optional docker run screenshot plus the instructor-side `docker_build_and_run` test, by reviewer decision. Every listed deliverable names its objective except Screenshot 4 (README), which is labeled a course-wide weekly log item (note N2). The Verify and Submit sections in content.md match `deliverables` in module.yaml one to one. |
| 5. security_validation | PASS | Ran a regex scan over every tracked module file for password, passwd, token, api key, secret, ghp_, github_pat_, sk-, AKIA, private-key headers, rm -rf, curl\|sh, sudo, chmod 777, --privileged, --force, pull_request_target and write-all. The only hits are the scan strings in `test_no_obvious_secret` and the text of the old report. The student workflow has `permissions: contents: read`, triggers only on push/pull_request, and uses no secrets. All student commands are non-destructive. Issue 14 (the repo-level secret patterns are narrow) is out of scope, as agreed. |
| 6. content_consistency | PASS | Schema and structural validators pass (18/18). The id `cnit381.w4.cicd`, the folder `cnit381-w4-cicd` and the unpadded week number follow the same convention as `cnit381.w9.ansible` and `cnit381.w11.restconf`. content.md says "Week 4" in Part 7 and in Submit. Stale-reference scan of the whole repo (excluding .venv) for `w03`, `W03`, `Week 3`, `week-3`, `cnit381-w3` and `cnit381.w3`: no hits outside the revision-1 report, which this report replaces. README.md, STATUS.md, metrics, orchestrator, CI and tests are clean. The only leftover is the branch name `module/cnit381-w03-cicd`, which is not a file (note N4). |

## Rubric scores (rubrics/lab.yaml, scale 1-4, threshold 3)

| Criterion | Score | Justification |
|---|---|---|
| objectives_measurable | 4 | Every verb is observable: generate, package and run, make/commit/merge, configure, diagnose and correct. obj4 is now "Configure" / apply, which fits pasting a given workflow. obj5 "Diagnose ... correct" / analyze fits Part 6. The five objective bullets at the top of content.md are word for word the module.yaml statements, and each one maps to a Part. |
| steps_reproducible | 3 | All six files are printed in full, and a test keeps them in sync with `labs/`. Exact commands are given for every step, with an activate-command table per shell. `.gitignore` now covers `venv/`. Part 4 tells students to pull main after the merge. Below 4 because Part 7 doesn't say whether to edit the README on GitHub or locally. If a student does it locally, their `main` is behind origin after the web commits in Parts 5 and 6, and Part 7 gives no `git pull` / `git push` (N1). Also, `python -m venv` may need `python3` on macOS. |
| verification_present | 3 | The Verify section has a check for every objective, and Submit asks for evidence of obj1, obj3, obj4 and obj5. The merged-PR screenshot now proves obj3. Below 4 because obj2's student evidence is optional (reviewer decision), so a student can skip the Docker part with no submitted trace. |
| difficulty_appropriate | 3 | Git, a local run, Docker, a PR, Actions, and break-and-fix in 75-90 minutes with all code given is reasonable for this course. `duration_min: 90` matches. The required break-and-fix step (reviewer decision) adds about 10 minutes, which still fits. Docker Desktop startup time is still the main time risk. |
| clarity | 4 | Plain, direct textbook prose. Short explanations of the template and the generator, and a one-line reason for `permissions`. No filler. One cosmetic oddity: the paragraph after the workflow wraps unevenly in the source (lines 268-271). This doesn't change the rendered output. |

## Revision-1 issues: status

| # | Issue | Status | Evidence |
|---|---|---|---|
| 1 | Lab code missing from content.md | Resolved | All six files embedded; `test_content_md_matches_lab_files` x6 pass. |
| 2 | venv committed by `git add .` | Resolved | Part 1 step 3 `.gitignore` has `configs/` and `venv/`, with the reason. |
| 3 | Objectives without student evidence | Resolved by reviewer decision | Four screenshots (merged PR obj3; passing run obj1/obj4; fail-then-pass obj5; README) plus an optional docker run screenshot for obj2. |
| 4 | Jinja2 3.1.4 advisories | Resolved | Jinja2==3.1.6, PyYAML==6.0.4 in `labs/requirements.txt` and content.md; Docker build installs them. |
| 5 | Tests not executed | Resolved | Evaluator ran them: 38 passed / 2 skipped; Docker 3 passed. |
| 6 | Week 3 vs Week 4 | Resolved | Renamed to w4 / Week 4; no stale references (gate 6). |
| 7 | Optional step made required | Reviewer decision: keep required | Part 6 and obj5 remain; Screenshot 3 assesses it. |
| 8 | obj4 Bloom level | Resolved | "Configure ..." / `bloom: apply`. |
| 9 | No setup-python | Resolved | `actions/setup-python@v7`, Python 3.11, matching the Dockerfile. |
| 10 | Action versions | Resolved (research-agent verified) | checkout@v7, setup-python@v7, upload-artifact@v7. Not independently checked live by the evaluator. |
| 11 | No permissions block | Resolved | `permissions: contents: read` in `labs/config-ci.yml` and content.md. |
| 12 | Id padding | Resolved | `cnit381.w4.cicd`, unpadded like w9/w11. |
| 13 | POSIX-only env syntax | Resolved | `env: {RUN_DOCKER: "1"}`. |
| 14 | Repo-level secret patterns / encoding | Out of scope (agreed) | Unchanged; not a module issue. |
| 15 | Repo-level CI/requirements | Info, updated | CI step points to `modules/cnit381-w4-cicd`; root requirements has `jinja2>=3.1.6`. CI still does not run the w9 tests (predates this module). |
| 16 | reviewed_by unset | Info, pending approval | Set on approval; bump version and changelog. |

## Issues for the human reviewer (revision 2)

No REQUIRED issues.

- N1. [content-developer] Part 7 doesn't say where to edit `README.md`. Students who do it locally after the web commits in Parts 5 and 6 will have a `main` that is behind origin, and Part 7 gives no `git pull origin main` before the edit or `git push` after. Either say "On GitHub, open `README.md`, click the pencil ..." to match Parts 5 and 6, or add the pull and push commands. Recommended.
- N2. [curriculum-architect] Screenshot 4 (README) isn't tied to any objective. It is labeled "weekly course log", so it is a course-level requirement, not an orphan assessment of this lab. Keep that label in the published docx so graders don't look for an objective. Note.
- N3. [human, repo-level, outside this module] The repo tracks 1,593 files under `.venv/`, committed in `c5f53cd` (scaffold), and `.gitignore` has no `.venv/` entry. The untracked `jinja2`/`markupsafe` folders in `git status` are a side effect. Recommend a separate PR that runs `git rm -r --cached .venv` and adds `.venv/` to `.gitignore`. Not a module gate failure. Recommended.
- N4. [info] The working branch is still named `module/cnit381-w03-cicd`. This doesn't affect any file. Consider naming the PR or branch for w4 so the history reads consistently.
- N5. [info] Commit `a786929` adds `sources/CNIT381_Lab_CICD_Pipeline.pdf` (about 500 KB) to the repo. This is fine if `sources/` is meant to hold the source PDFs (see `sources/README.md`).
- N6. [info] Before publishing, `content.md` Part 2 could note that macOS/Linux users may need `python3 -m venv venv`. Minor.
- N7. [process] On approval: set `provenance.reviewed_by`, set `status` past draft, bump `version` (semver), and add the approval to `changelog`, per CLAUDE.md conventions.

## Overall

**PASS** (revision 2 of 2). Required fixes: none. The module can go to a pull request
for human approval. N1 is a small, worthwhile content fix that the reviewer may ask for
in the PR. N3 is a repo-level cleanup for a separate PR.
