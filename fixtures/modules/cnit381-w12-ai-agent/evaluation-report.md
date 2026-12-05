# Evaluation report: modules/cnit381-w12-ai-agent (id cnit381.w12.ai-agent, v0.1.0, draft)

> Produced by the `evaluator` subagent, **revision 2 of 2** (`max_revisions: 2`), on
> 2026-12-03 against HEAD `b246551` on branch `module/cnit381-w12-ai-agent` (module folder
> untracked, not yet committed). Source: `sources/CNIT381 Building An AI Network Agent.pdf`
> (9 pages, text read with pypdf 7.2.0). This run executed the tests itself (results below).
> The evaluator did not edit any module content, tests or config.

**Verdict: PASS.** All six gates pass, and every rubric criterion scores at or above the
threshold of 3. Revision 1's only REQUIRED fix (R1) is resolved. There are no REQUIRED fixes
left. The items below are notes for the human reviewer, and some can't be checked offline.
Golden rule 1 still applies: a person must approve the PR before merge.

## Revision history

| Rev | Verdict | Required fixes |
|---|---|---|
| 1 | FAIL | R1: the `run_show_command` guard could be bypassed with an embedded newline, so content.md's claim that the tool is read-only was false. |
| 2 | PASS | None. R1 fixed. N4 and N6 also fixed. |

## What changed since revision 1 (verified by the evaluator)

| Item | Status | Evidence |
|---|---|---|
| R1 newline bypass | Fixed | `labs/net_mcp_server.py` lines 29-30 refuse any command containing `\n` or `\r`, and run that check before opening an SSH session. content.md has the same code in Part 2 (line 115), and lines 160-164 explain both checks and why the second one is needed. The new test cases (`test_lab.py` line 105) are `"show clock\nwrite memory"`, `"show clock\rconf t"` and `"show run\n"`. Note: a trailing newline is also refused. That is strict but safe. |
| N4 non-ASCII password, key file permissions | Fixed | `network_app.py` line 123 compares `entered.encode()` with `expected.encode()`. `test_password_gate_handles_non_ascii` covers it. content.md line 68 adds `chmod 600 ~/.anthropic_key`. |
| N6 Part 6 second terminal | Fixed | content.md lines 428-436 say to open a second terminal, export the key and the same password again, then restart. Minor leftovers: no `cd` to the lab folder and no editor is named (N6b). |
| Changelog | Updated | module.yaml lines 67-70 list the revision-1 fixes. `version` is still 0.1.0, which is fine for a draft. Bump it on approval (N8). |
| N1, N2, N3, N5 | Not changed by decision | See notes below. |

## Test evidence (run by the evaluator, Windows, `.\.venv\Scripts\python.exe`, Python 3.11.9)

| Command | Result |
|---|---|
| `python -m pytest validation/ -q` (what `make validate` runs) | 30 passed |
| `cd modules/cnit381-w12-ai-agent; ..\..\.venv\Scripts\python.exe -m pytest tests/ -q -rs` | 17 passed, 0 skipped (revision 1: 16; added `test_password_gate_handles_non_ascii`, and the newline cases were added to the existing guard test) |
| `test_real_mcp_handshake_lists_tools` (included above) | Passed with the real MCP SDK (mcp 1.30.0): listed exactly the four tools over stdio |
| ntc-templates 9.4.1 parse of a sample `show ip interface brief` (revision 1) | Keys are `interface, ip_address, status, proto`, so the dashboard's `proto` count is correct |

Venv: mcp 1.30.0, netmiko 4.8.0, ntc-templates 9.4.1, textfsm 2.1.1. anthropic and streamlit
are **not installed**, so the tests use fakes for both.

## Gate table

| Gate | Result | Evidence |
|---|---|---|
| 1. technical_accuracy | PASS (with note) | R1 is resolved, and the read-only claim in content.md is now true for one line at a time. Also verified: MCP client/server (real handshake); the agent loop sends `resp.content` back unchanged with thinking blocks; `tool_result` blocks are correct; `MAX_ROUNDS` and the stop-reason fallback work; the dashboard field `proto`; `st.dataframe` without `use_container_width`; and the `127.0.0.1` tunnel note. Per the instructor, `st.rerun`, `st.session_state`, `hmac.compare_digest` and `__main__` under Streamlit work as intended. Note (N1): the coordinator says `claude-haiku-5-5`, the $0.10/$0.50 per MTok price (which matches "about 10x cheaper" than Haiku 4.5) and `output_config` effort come from the bundled claude-api reference. The evaluator had no live docs access and did not check them independently. |
| 2. executable_lab_testing | PASS | 17/17 pass, none skipped, including the real MCP handshake. `test_content_md_matches_lab_files` passes, so content.md and `labs/` agree after the edits. The working-tree CI step and root `requirements.txt` additions (`mcp>=1.25,<2`, `netmiko>=4.8`) are still uncommitted; include them in the PR. |
| 3. instructional_quality | PASS | Rubric scores 3/4/3/3/4 (table below). |
| 4. assessment_alignment | PASS (with note) | All 5 objectives have `assessed_by`. Deliverables map to objectives. Screenshot 4 is labeled "weekly course log" (course-level, as in w4). No orphans. Note (N2): obj2 ("Explain") and obj5's tunnel/password part have no student-produced evidence. The coordinator reports that the instructor chose the deliverables. |
| 5. security_validation | PASS | Secret scan (as in revision 1) found only the documented `cisco/cisco` CML defaults, the `$(cat ~/.anthropic_key)` export, the placeholder password and the test's scan strings. Key handling: the key is stored in a file, the file is `chmod 600`, only 7 characters are echoed, and `.anthropic_key` is gitignored. The public tunnel is password-gated with a byte-wise constant-time compare. The show tool is now limited to a single `show` line. The direct-apply warning remains. |
| 6. content_consistency | PASS (with note) | Schema and structural validators: 30/30. Prerequisites resolve. Each changelog item is in content.md and `labs/` (revision-1 table still holds; the new fixes are checked above). Week 12 is used throughout. Note (N3): the w9 module's inventory (SW1 = .4, R3 = .3) conflicts with this lab's SW1 = 192.168.100.3. The coordinator reports that the instructor will confirm the addressing. |

## Source coverage

Unchanged from revision 1: every section of the source PDF (header, How It Fits Together,
Parts 1-7, What to Submit, all 11 troubleshooting items) appears in content.md in order. The
TODO is now its own Part 6, the truncated dashboard step is completed, and the README part is
relabeled Week 12.

## Rubric scores (rubrics/lab.yaml, scale 1-4, threshold 3)

| Criterion | Score | Justification |
|---|---|---|
| objectives_measurable | 3 | The verbs are observable and match Parts 2-7. Below 4 because obj2 ("Explain") is not measured by any student artifact (N2). |
| steps_reproducible | 4 | Up from 3. Part 6 now covers the second terminal and the exports again, which was the one realistic failure. The code is given as heredocs and tested against `labs/`. Small gaps only (N6b). |
| verification_present | 3 | The Verify section covers the gate, the agent and the dashboard. Screenshots cover obj2/3, obj4 and obj5's expander. Nothing shown to a grader covers obj2's explanation or the password-protected tunnel (N2). |
| difficulty_appropriate | 3 | All code is given, with one small extension. 120 minutes is realistic. Time risks (SSH latency, shared-key 429s, tunnel URL changes) are covered in troubleshooting. |
| clarity | 4 | Plain, direct prose. The new explanation of the newline check is short and teaches why a prefix check alone is not a guard. |

## Not verifiable offline

- **No devices:** netmiko against CML IOS; whether the Part 5 prompts produce working EIGRP and VLAN config; real `show ip interface brief` output.
- **No API key, and `anthropic` is not installed:** that the model ID exists, its pricing and thinking default, `output_config` effort on Haiku, and the SDK version that accepts the `output_config` keyword. These rely on the claude-api reference the coordinator cites.
- **`streamlit` is not installed:** the gate and navigation were tested only against a mock. Runtime behavior is taken as correct per the instructor.
- **No network:** the cloudflared download, the quick tunnel, and the mcp 2.x rename.

## Issues for the human reviewer (revision 2)

No REQUIRED issues.

- N1. [research-agent / reviewer] Model ID, price and `output_config` are sourced from the bundled claude-api reference, not checked live by the evaluator. Consider pinning a minimum `anthropic` version in the Part 1 install line so an old SDK can't reject `output_config`. Recommended.
- N2. [curriculum-architect] obj2 and obj5's tunnel/password part have no student evidence. The coordinator reports the deliverables are the instructor's choice. Reviewer decision.
- N3. [curriculum-architect, cross-module] The w9 inventory conflicts with this lab's SW1 = .3. The coordinator reports the instructor will confirm the addressing. Resolve before publishing.
- N5. [content-developer] Not changed. content.md says the check prints the first 7 characters, but not that those are always `sk-ant-` or what an empty result means. Minor.
- N6b. [content-developer] Part 6: add `cd` to the lab folder in the second terminal and name an editor (for example `nano network_app.py`). Minor.
- N7. [info] Commit the CI step, the root `requirements.txt` lines and `sources/CNIT381 Building An AI Network Agent.pdf` with this module. Keep `sources/CNIT381_Lab_Config_Pipeline.pdf` out unless intended.
- N8. [process] On approval: set `provenance.reviewed_by`, move `status` past draft, bump `version`, and update `changelog`.

## Overall

**PASS** (revision 2 of 2). Required fixes: none. The module can go to a pull request for
human approval. Resolve N3 (IP addressing) before publishing. N1, N5 and N6b are worthwhile
but optional.
