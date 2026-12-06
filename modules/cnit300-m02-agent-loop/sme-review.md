# SME review 2: cnit300.m02.agent-loop (v0.2.0)

Reviewer: sme-reviewer · Date: 2026-12-05 · Pinned: strands-agents 1.69.0 (read from `.venv/Lib/site-packages/strands`)
Scope: `content.md`, `labs/`, `tests/test_lab.py`, `module.yaml`. This is a static review against the installed source
and the official docs. I did not run the suite. The team reports that it passes, and that the pristine starter fails
with `CNIT300_CHECK_STARTER=1`.

## Verdict: **approve with minor changes**

All 16 findings from review 1 are resolved (two blockers, five majors, nine minors). The new code is correct
against 1.69.0:
- The response-counting cap, the shared circuit breaker (closed, open, half-open, cool-down), the `CNIT300_IMPL`
  fixture, and the `builtin_limits` demo all behave as described.
- The checkpoint and quiz arithmetic is correct.
- The AIP-C01 box matches the official exam guide.

The eight new findings below are all minor. None blocks release. N1 and N2 should be fixed before students see the
module.

---

## Review 1 findings: resolution

| ID | Status | Evidence |
|---|---|---|
| **B1** Tests never run student code | **Resolved** | The `impl` fixture loads `labs/<CNIT300_IMPL>`, and every checkpoint command sets `$env:CNIT300_IMPL = "starter"`. The CI-only checks are `test_pristine_starter_runs_away` (it walks `__cause__` to find `ScriptExhausted`), `_lacks_check_inventory`, and `_does_not_resume_history`. Task 02b (`history` → `messages=copy.deepcopy(...)`) gives obj1's state test something the student builds. The default is `solution`, not `starter` as review 1 suggested. That is acceptable because §10 covers the false pass. See N8 for a small hardening. |
| **B2** Starter-shape test fails on finished work | **Resolved** | The shape asserts moved to `@ci_only test_pristine_starter_shape`. `test_starter_imports_and_answers_order_question` passes on both the pristine and the finished starter. |
| **M1** Built-in `limits` / `cancel_signal` not mentioned | **Resolved** | §01 now says "By default nothing limits the loop." The §06 subsection and `builtin_limits.py` match `types/agent.py` `Limits` (L154–199), `Agent.__call__` (L982–997), and `Agent.cancel` (L688–760), including "on an idle agent… cancels the next invocation". `retry_strategy=None` disabling retries is correct (agent.py L598–600). See N5 for two missing caveats. |
| **M2** Retries consume the cap | **Resolved** | `MaxIterations` counts in `AfterModelCallEvent` only when `stop_response` is set. That is correct for throttling: `ModelRetryStrategy` retries exceptions only (`event_loop/_retry.py` L74–83), and the exception path has `stop_response=None` (event_loop.py L829–836). The `stop_reason(agent)` guard is needed and correct, because the `cancel` path fires `AfterModelCallEvent` with a stop message (L684–693). `test_max_iterations_ignores_model_retries` proves it. The §07 design limit was added. See N3 for one overgeneralization. |
| **M3** "Circuit breaker" was a per-run counter | **Resolved** | The breaker is now closed, open, and half-open with a cool-down, and its state is shared (`reset()` is a no-op). It counts only `store_unavailable`, uses `SequentialToolExecutor`, and skips calls with `cancel_tool`. Skipped calls are excluded through `AfterToolCallEvent.cancel_message`, which is set for hook-cancelled calls (`tools/executors/_executor.py` L252–273). Six tests cover the states. See N2 for concurrency. |
| **M4** Wrong claim about tool exceptions | **Resolved** | §02 now says that `@tool` catches exceptions and gives three reasons for structured errors. The troubleshooting row was replaced. |
| **M5** No AIP-C01 framing | **Resolved** | The "On the exam" box and "In-process hooks and service-level guards" were added. The box matches the guide: Domain 2 is "26% of scored content", and the Skills 2.1.1, 2.1.3, 2.1.6, and 2.4.3 wording matches the exam guide. Step Functions `TimeoutSeconds`/`Retry`/`Catch`, the Lambda timeout, and IAM scoping are described correctly. |
| **m1** URLs | **Resolved** | All four Strands URLs load with the expected titles (Agent loop, State Management, Create custom tools, Hooks). The Hooks page confirms reverse order for After events. |
| **m2** Callback ordering | **Resolved** | §03 now covers reverse order for After* events. §06 explains that `end_turn` ends the run before any further model call. |
| **m3** Tokens vs dollars; overshoot | **Resolved** | §04 now covers price weighting and the cache-token fields. §07 covers `projected_input_tokens` + `max_tokens` (event_loop.py L641–651). The example now uses 4,600/1,300, which no longer gives away Q3. |
| **m4** Stop text leaks limits | **Resolved** | `STOP_MESSAGE` is neutral, and the detail goes only to the log and `agent.state`. `assert_neutral_stop` enforces both. The history effect is explained. |
| **m5** Timeout test misnamed | **Resolved** | Split into `test_timeout_uses_real_clock_by_default` (`clock is time.monotonic`) and `test_zero_timeout_stops_before_first_call`. |
| **m6** Live test unbounded | **Resolved, with residue** | Region, an inference-profile ID, the single IAM action (`InvokeModelWithResponseStream`), `aws login` / SSO, and a token bound are now stated. The installed botocore has the `login` credential provider (`credentials.py` L2735). See N1 and N6. |
| **m7** Tool-result auto-detection | **Resolved** | `_store_result` wraps data explicitly, and §02 explains why. `test_success_is_wrapped_as_explicit_tool_result` checks it. |
| **m8** Conversation manager omitted | **Resolved** | §07 now mentions the sliding-window manager. |
| **m9** Unused `mcp` in software | **Resolved** | Removed from `module.yaml`. |

---

## New findings

### N1 (minor). The "Enable model access" step is outdated

- **Location:**
  - `content.md` §09: "Enable model access for it in the Bedrock console first."
  - `tests/test_lab.py` `test_live_bedrock_smoke` docstring: "Enable model access for it in the Bedrock console first."
- **What is wrong:**
  - Since October 2025, all serverless Bedrock models are enabled by default, and the model access page is
    retired. Students will look for a page that no longer exists.
  - Anthropic models still need a one-time usage form.
  - Access is now governed by IAM and SCPs.
- **Fix:** Replace the sentence with: "Serverless models such as Nova Micro are enabled by default. Anthropic models
  need a one-time use-case form the first time. Your IAM policy (below) controls access."
- **Source:** https://aws.amazon.com/about-aws/whats-new/2025/10/amazon-bedrock-automatic-enablement-serverless-foundation-models

### N2 (minor). The shared breaker is not thread-safe, and half-open admits more than one trial across agents

- **Location:** `content.md` §06: "give every agent that calls the store the same `CircuitBreaker` object" and
  "Half-open. One trial call." `stopping.py` `CircuitBreaker.before_tool_call`.
- **What is wrong:**
  - The lesson tells a server to share one breaker across per-message agents. A server handles those messages
    concurrently.
  - `before_tool_call` does nothing when `state == HALF_OPEN`. While one agent's trial call is in flight, every
    other agent's store call goes through too.
  - The state changes (`failures += 1`, `state, failures = CLOSED, 0`) are unsynchronized.
  - `SequentialToolExecutor` serializes calls within one agent only, so §06's claim that it prevents several trial
    calls holds only for a single agent.
  - The lesson also does not say that the per-run conditions (`MaxIterations`, `TokenBudget`, `Timeout`) must
    **not** be shared. Their counters live on the instance. A student who shares the whole
    `default_stopping_conditions()` list gets counters mixed across tickets.
- **Fix:**
  - Either add a `threading.Lock` around state changes and cancel other calls while a trial is in flight (for
    example, a `trial_in_flight` flag), or state the single-threaded limitation plainly in §06.
  - Add: "Create the three per-run conditions fresh for each agent, and share only the breaker."
  - Point to the later module for a cross-process store, as the AWS pattern does with DynamoDB.
- **Source:** AWS Prescriptive Guidance, circuit breaker, "Multithreaded calls":
  https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/circuit-breaker.html

### N3 (minor). "Counting only real responses… ignores retries" is true for throttling only

- **Location:** `content.md` §03: "A failed attempt reaches `AfterModelCallEvent` with `stop_response` set to
  `None`, so counting only real responses there ignores retries."
- **What is wrong:**
  - In 1.69.0, a `tool_use` reply with no `toolUse` block is retried up to twice (`_MAX_EMPTY_TOOL_USE_RETRIES`,
    event_loop.py L810–820) after `AfterModelCallEvent` has fired **with** a `stop_response`. The same holds for
    any hook that sets `event.retry` on a response.
  - `MaxIterations` counts those retries, and `TokenBudget` adds their tokens. Both are defensible, because the
    model did respond and was billed. The sentence still overstates the guarantee.
- **Fix:** Say "ignores throttling retries". Add one clause: "A retried malformed reply is counted, because the model
  answered and you paid for it."
- **Source:** `strands/event_loop/event_loop.py` L799–825; `strands/event_loop/_retry.py` L74–83.

### N4 (minor). Quiz Transcript D contradicts the lesson on growing input

- **Location:** §08 Transcript D: "Each run makes 2 model calls… and uses about 600 tokens."
- **What is wrong:**
  - §04 and Q5 teach that each call resends the conversation, so later runs cost more. Fifteen runs on one
    conversation cannot each use 600 tokens.
  - Q14's expected answer (15 × 600 = 9,000) is therefore wrong for an attentive student.
- **Fix:** Either give rising per-run figures, or say "an average of about 600 tokens per run". Then ask in Q14 why
  the figure rises, and how the sliding-window manager limits the rise.

### N5 (minor). The built-in limits section omits two caveats it relies on elsewhere

- **Location:** §06 "The built-in limits in Strands 1.69.0", and `builtin_limits.py` `ask_with_deadline`.
- **What is wrong:**
  1. Both token limits are soft. `total_tokens` and `output_tokens` "can overshoot" by one response, exactly like
     `TokenBudget`. The section suggests that only the hook overshoots.
  2. `cancel_signal` is cooperative. It is checked during model streaming and before tool execution, so a hung
     non-MCP tool is not interrupted, which is the same limitation §07 gives for `Timeout`.
  3. The docstring also says that an already-set event "may" still issue one model request, which records the user
     turn. It adds: "Clear the event before reusing it."
  4. `ask_with_deadline(..., cancel_signal=e)` never clears a caller's event, so reusing it cancels the next call
     at once.
- **Fix:** Add two sentences: "Token limits are soft, like `TokenBudget`" and "Cancellation is cooperative. Use a
  fresh event per call, or clear it."
- **Source:** `strands/agent/agent.py` L696–700 and L982–997;
  https://strandsagents.com/docs/user-guide/sdk/agents/agent-loop/

### N6 (minor). The live cost bound is right, but the reasoning is muddled

- **Location:** §09 "Worst-case cost" and the `test_live_bedrock_smoke` docstring: "It stops once 4,000 tokens are
  used… overshoot… under 7,000 tokens."
- **What is wrong:**
  - The binding limit is `MaxIterations(3)`, not the budget. The bound is at most 3 calls × (input + 256 output).
  - The "about 2,000 input" figure is an unstated assumption.
- **Fix:**
  - Rewrite the bound as: "At most 3 model calls. Each sends the system prompt, two tool specs, and a short history
    (well under 2,000 tokens) and returns at most 256 tokens. That is under 7,000 tokens."
  - Optionally state the dollar ceiling at the current Nova Micro price from the pricing page.
  - Optional least-privilege tightening: add a `bedrock:InferenceProfileArn` condition on the foundation-model
    statement, so the model can be invoked only through the profile.
- **Source:** https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-prereq.html;
  https://aws.amazon.com/bedrock/pricing/

### N7 (minor). The AIP-C01 box could also name Skill 2.5.1

- **Location:** §07 "On the exam" box.
- **What is wrong:** This is not an error. Skill 2.5.1 ("token limit management, retry strategies to handle model
  timeouts") matches §04 and the §07 retry discussion more directly than 2.4.3 does. 2.4.3 names "the AWS SDK for
  exponential backoff… fallback mechanisms for graceful degradation", and the neutral `STOP_MESSAGE` is a fair
  example of graceful degradation worth pointing out.
- **Fix:** Optionally add 2.5.1 next to 2.4.3.
- **Source:** https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01-domain2.html

### N8 (minor). The test harness and contract can be tightened

- **Location:** `tests/test_lab.py` (`IMPL_NAME` defaults to `solution`); `module.yaml` obj2 `assessed_by`.
- **What is wrong:**
  - A student who runs a bare `python -m pytest tests -q` sees an all-green run against the solution. §10 explains
    this, but nothing in the run itself shows which code was tested.
  - obj2's `assessed_by` lists only the four "stops at" tests. The breaker's defining behavior (fails fast on the
    next message, half-open recovery) and the retry-safe cap are tested but not part of the contract.
- **Fix:**
  - Add a `pytest_report_header` (in a module `conftest.py`) that prints `CNIT300_IMPL=<name>` at the top of every
    run.
  - Optionally add `max_iterations_ignores_model_retries`, `open_breaker_fails_fast_on_next_message`, and
    `circuit_breaker_half_open_recovers` to obj2's `assessed_by`. A module.yaml change needs a version bump.

---

## Verified correct (no action)

- **Hook mechanics in 1.69.0:**
  - `BeforeToolCallEvent.cancel_tool` gives an error `toolResult` with that text, and `AfterToolCallEvent` fires
    with `cancel_message` set.
  - `AfterToolsEvent.end_turn` and the reverse order for After events (`events.py` L215, L312, L404) behave as
    described.
- **Built-in limits:** `limits={"turns": 3}` → `limit_turns` after 3 model calls. `agent.cancel()` is thread-safe and
  idempotent. The `stop_reason` values are as listed. `limit_structured_output_attempts` also exists but is
  irrelevant here.
- **Checkpoints:** the values are consistent with the code: 03 `max_iterations 3`; 04 `token_budget 2`, then
  `token_budget 6` at 180 per call; 05 `timeout 0`; 06 `circuit_open 3 3 open`, then `circuit_open 4 3 open`; and 06b
  `max_iterations` at 6 calls.
- **Quiz answers:** Transcripts A–C work out correctly under the stated defaults:
  - A: `token_budget` stops the run before step 11, at 2,750 tokens (750 over). Without the budget,
    `max_iterations` stops it before step 13. The breaker never opens.
  - B: the breaker never opens, and `max_iterations` stops the run before step 13.
  - C: the breaker opens at 14:02:05, fails fast at 14:02:20, and at 14:02:50 lets a half-open trial through,
    which succeeds and closes it.
- **Security and cost:** the module has no secrets (the scan covers labs, tests, content, and yaml) and uses no access
  keys. The live check is opt-in, with retries off. No AWS resources are created, and the cleanup in §09 is accurate.
