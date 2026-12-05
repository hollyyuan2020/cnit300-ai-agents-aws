# Evaluation report: modules/cnit381-w2-docker (id cnit381.w2.docker, v0.1.0, draft)

> Produced by the `evaluator` subagent, **revision 1 of 2** (`max_revisions: 2`), on
> 2026-12-03 against HEAD `a9d8cf8` on branch `module/cnit381-w2-docker` (module folder
> untracked, not yet committed). Source: `sources/CNIT381_Lab_Docker.pdf` (text read with
> pypdf). This run executed the tests itself (results below). The evaluator did not edit any
> module content, tests or config.

**Verdict: PASS.** All six gates pass, and every rubric criterion scores at or above the
threshold of 3. There are no REQUIRED fixes. The items below are recommendations and notes.
Golden rule 1 still applies: a person must approve the PR before merge, and on approval
bump the version, set `provenance.reviewed_by`, and update `changelog`.

## Test evidence (run by the evaluator, Windows, `.\.venv\Scripts\python.exe`)

| Command | Result |
|---|---|
| `python -m pytest validation/ -q` (what `make validate` runs) | 24 passed |
| `cd modules/cnit381-w2-docker; python -m pytest tests/ -v -rs` | 11 passed, 1 skipped (`test_docker_build_and_run`: "set RUN_DOCKER=1 to build and run the image") |
| `RUN_DOCKER=1 python -m pytest tests/ -q -k docker` (from the module folder) | 12 passed (real `docker build` + `docker run` on `python:3.13-slim`, `/check` returned `{"duplicates": [], "ok": true}`) |
| `docker run --rm cnit381-ip-checker-test` (inspect built image) | Python 3.13.18, Flask 3.1.3, Werkzeug 3.1.9 |

Venv versions: Flask 3.1.3, Werkzeug 3.1.9. Note: `-k docker` selects all 12 tests, not only
the Docker test, because the folder name `cnit381-w2-docker` contains "docker" (note N4).

## Gate table

| Gate | Result | Evidence |
|---|---|---|
| 1. technical_accuracy | PASS (with note) | Both pins exist and install: the image build installed Flask 3.1.3 and Werkzeug 3.1.9, and the venv has the same. `python:3.13-slim` exists and runs (Python 3.13.18). Python 3.11 end of life in October 2027 is correct. `test_index_and_check_pass` and `test_duplicate_ip_is_flagged` confirm the exact PASS/FAIL strings and JSON shown in Parts 5 and 6. The `host="0.0.0.0"` explanation is correct. `docker exec -it web bash` works on the Debian-based nginx image. Note: the CVE IDs in the changelog (CVE-2026-27205, CVE-2026-102598), the Docker 29.x version, the installer label "Use WSL 2 instead of Hyper-V", and the app.docker.com token path with "Repo Read & Write" rely on the research-agent. The evaluator had no live docs access and did not check them. CVE-2026-102598 has an unusual 6-digit sequence number; confirm it before publishing (N2). |
| 2. executable_lab_testing | PASS | All 11 offline tests pass. The Docker test, skipped by default with a documented reason, passed with `RUN_DOCKER=1`. `test_content_md_matches_lab_files` passes for all four lab files, so content.md and `labs/` agree. The working-tree `curriculum-ci.yml` adds `cd modules/cnit381-w2-docker && python -m pytest tests/ -q`, and root `requirements.txt` adds `flask>=3.1.3`, so CI can import the app (both uncommitted; include them in the PR). |
| 3. instructional_quality | PASS | Rubric scores 4/3/3/3/4. Nothing is below the threshold of 3 (table below). |
| 4. assessment_alignment | PASS (with note) | All 5 objectives have a non-empty `assessed_by`, and every assessment maps to an objective. Both deliverables name their objective: Screenshot 1 (Docker Hub, obj5) and Screenshot 2 (GitHub repo with `docker-practice/`, obj3). The Submit section matches `deliverables` one to one and states that obj1, obj2 and obj4 are checked as students work. No orphan objective or orphan assessment. Note: obj1, obj2 and obj4 have no submitted student evidence, which follows the source's two-screenshot design (N1). |
| 5. security_validation | PASS | Ran a regex scan over every module file (excluding `__pycache__`) for password, passwd, token, api key, secret, ghp_, github_pat_, sk-, AKIA, dckr_pat_, private-key headers, rm -rf, curl\|sh, sudo, chmod 777, --privileged and --force. The only hits are instructional text about the Docker Hub access token and the scan strings in `test_no_obvious_secret`. No secrets. The token guidance is sound: least-privilege "Repo Read & Write", "never commit it to Git", never show it in a screenshot, revoke if leaked. Destructive commands are scoped to the lab's own containers and images (`docker rm -f ip-checker`, `docker rmi ip-checker ...`). `wsl --install` as Administrator is the documented install step. `labs/__pycache__/` is covered by `.gitignore`. |
| 6. content_consistency | PASS (with note) | Schema and structural validators pass (24/24). Id `cnit381.w2.docker` and folder `cnit381-w2-docker` follow the unpadded convention of w4, w9 and w11. "Week 2" is used throughout (Part 9 heading, commit message, Screenshot 2, Submit); the source's Week 3 references are gone. `duration_min: 75` matches "60–75 minutes". Changelog-to-content check, every listed change verified in both content.md and `labs/` where applicable: Flask 3.1.3 and Werkzeug 3.1.9 (content.md lines 161-162, `labs/requirements.txt`); `python:3.13-slim` (content.md line 168, `labs/Dockerfile`); Docker 29.x (line 43); `wsl --update` (line 32); installer label (line 36); app.docker.com and Repo Read & Write (lines 219-222, 316); 0.0.0.0, Dockerfile and rebuild explanations (lines 154-157, 177-180, 205-206); AirPlay note and push-denied troubleshooting (lines 309-317). Cross-module note: w4 still uses `python:3.11-slim`, so students move from 3.13 in Week 2 back to 3.11 in Week 4 (N3). |

## Source coverage (sources/CNIT381_Lab_Docker.pdf vs content.md)

Every source step is present, in order, with the same commands:

| Source section | content.md | Status |
|---|---|---|
| Header, objectives, Before You Start | Title, Objectives, intro, Prerequisites | Covered. Objectives rewritten as the five measurable module.yaml statements. Prereq "Week 1 and 2" became "Week 1" (consistent with this being Week 2). |
| Part 1 steps 1-5, daemon and macOS notes | Part 1 steps 1-5, both callouts | Covered; `wsl --update` added. |
| Part 2 steps 1-3 (nginx) | Part 2 steps 1-3 | Covered verbatim. |
| Part 3 steps 1-2 (folder, notes.md) | Part 3 steps 1-2 | Covered. |
| Part 4 (devices.txt, app.py, requirements.txt, Dockerfile, layer-cache note) | Part 4 | Covered; code identical except the version updates; explanations added. |
| Part 5 steps 1-3 | Part 5 steps 1-3 | Covered. |
| Part 6 steps 1-4 | Part 6 steps 1-4 | Covered; step 3 adds the expected `/check` JSON. |
| Part 7 steps 1-5, token warning, Screenshot 1 | Part 7 steps 1-5, callout, Screenshot 1 | Covered; token path and permission updated. |
| Part 8 pull and test | Part 8 | Covered verbatim. |
| Part 9 steps 1-3, Screenshot 2 | Part 9 steps 1-3, Screenshot 2 | Covered; Week 3 -> Week 2. |
| What to Submit | Submit | Covered; objective numbers added. |
| Command Reference | Command reference | Covered, all 11 entries. |
| Troubleshooting (4 items) | Troubleshooting (5 items) | Covered; AirPlay note, stale-page item and push-denied added. |

## Rubric scores (rubrics/lab.yaml, scale 1-4, threshold 3)

| Criterion | Score | Justification |
|---|---|---|
| objectives_measurable | 4 | Every verb is observable: install and verify, run/inspect/enter/stop/remove, write and build, run and verify, tag/push/pull/run. All are `bloom: apply`, which fits a guided lab. The five objective bullets at the top of content.md are word for word the module.yaml statements, and each maps to one or more Parts (1, 2, 4-5, 5-6, 7-8). |
| steps_reproducible | 3 | All four files are printed in full, and a test keeps them in sync with `labs/`. Every step has exact commands and the expected output. Below 4 because the terminal `curl` commands in Parts 5 and 8 are run "in PowerShell or the VS Code terminal", and in Windows PowerShell 5.1 `curl` is an alias for `Invoke-WebRequest`. It prints a response object, not the JSON shown, and recent Windows updates can show a script-execution security prompt. `curl.exe` avoids both (N5). |
| verification_present | 3 | The Verify section has a check for obj1, obj4 and obj5, and Part 2 names the nginx page for obj2. Submit collects evidence for obj3 and obj5. Below 4 because obj1, obj2 and obj4 have no submitted evidence. The Docker Hub push implies a working install and a built image, but nothing a grader sees shows the PASS/FAIL check (N1). |
| difficulty_appropriate | 3 | Container basics, a given Dockerfile, a break-and-fix, and a registry push are right for week 2. All code is given. `duration_min: 75` matches the stated 60–75 minutes for students who already have Docker. A first-time WSL 2 plus Docker Desktop install with a restart can take 20-30 minutes on its own and is the main time risk. Consider asking students to do Part 1 before lab. |
| clarity | 4 | Plain, direct textbook prose. The added explanations (0.0.0.0, Dockerfile lines, layer cache, why rebuild, host vs container port in Part 8) are short and useful. No filler. |

## Issues for the human reviewer (revision 1)

No REQUIRED issues.

- N1. [curriculum-architect] obj1, obj2 and obj4 have no student-submitted evidence; Submit says they are "checked as you work". This matches the source. If graders need proof of the PASS/FAIL check (obj4), add an optional or required Screenshot 3 of the FAIL page from Part 6. Reviewer decision. Recommended.
- N2. [research-agent] Confirm the CVE IDs in the changelog, especially CVE-2026-102598 (unusual 6-digit sequence number), and the current Docker Desktop installer label and token UI path. The evaluator could not check these live. Recommended before publishing.
- N3. [curriculum-architect, cross-module] w2 uses `python:3.13-slim`, w4 uses `python:3.11-slim`. The w2 changelog's reason (3.11 end of life in 2027-10) also applies to w4. Consider aligning w4 in a separate change, and consider listing `cnit381.w2.docker` as a prerequisite of `cnit381.w4.cicd`, since w4 uses Docker. Not a gate failure for this module.
- N4. [lab-engineer] module.yaml `validation.technical[1]` uses `-k docker`, which selects all 12 tests because the folder name contains "docker". It still passes, but use `-k docker_build_and_run` to run only the Docker test as intended. Minor.
- N5. [content-developer] In Parts 5 and 8 (and the Verify section), use `curl.exe` on Windows, or add a one-line note that Windows PowerShell's `curl` is `Invoke-WebRequest`. Recommended.
- N6. [info] The CI step and the `flask>=3.1.3` line in root `requirements.txt` are working-tree changes. Include them in the same PR, or CI will not run or will not be able to import this module's tests.
- N7. [info] `sources/CNIT381_Lab_Docker.pdf` is untracked. Commit it with the module if `sources/` is meant to hold the source PDFs, as was done for w4.
- N8. [process] On approval: set `provenance.reviewed_by`, set `status` past draft, bump `version` (semver), and add the approval to `changelog`, per CLAUDE.md conventions.

## Overall

**PASS** (revision 1 of 2). Required fixes: none. The module can go to a pull request for
human approval. N1, N2 and N5 are worthwhile before publishing. N3 is a cross-module item
for a separate change.
