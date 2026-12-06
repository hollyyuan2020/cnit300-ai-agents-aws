# SME review: cnit300.m02.agent-loop (v0.1.0)

Reviewer: sme-reviewer · Date: 2026-12-05 · Pinned: strands-agents 1.69.0 (read from `.venv/Lib/site-packages/strands`)
Scope: `content.md`, `labs/`, `tests/test_lab.py`, `module.yaml`. Static review against the installed source and the
official docs. I did not execute the test suite.

## Verdict: **revise**

The Strands mechanics in the lesson are mostly right. `BeforeModelCallEvent.cancel`, `AfterToolsEvent.end_turn`,
`stop_response.message["metadata"]["usage"]`, `agent.state`, and `event_loop_metrics.accumulated_usage` all behave as
described in 1.69.0. The checkpoint and quiz arithmetic is correct. The module has no secrets and creates no AWS
resources.

It needs revision for three reasons:

1. The lab tests never run student code, so they cannot prove the objectives.
2. One test fails on a correctly completed starter, yet checkpoint 06b says the full suite passes.
3. The lesson does not mention the built-in `limits` and `cancel_signal` controls in 1.69.0. It also misses two hook
   interactions (retries and concurrency) that change when the stops fire.

---

## Blockers

### B1. The objective tests run against `labs/solution`, never the student's `labs/starter`

- **Location:** `tests/test_lab.py`: `agent_mod = importlib.import_module("solution.support_agent")` and
  `stopping = importlib.import_module("solution.stopping")`. In `content.md` §02: "The lab tests import
  `labs/solution`, the reference your work is held to." Checkpoints 02–06 ("The three tests pass", "Both tests
  pass", and so on) depend on these tests.
- **What is wrong:**
  - Every `lab_tests.*` item listed in `module.yaml` (`agent_calls_tool`, `stops_at_max_iterations`, and the rest)
    passes on a fresh clone before the student writes a line. They do not show that a student met obj1 or obj2,
    and the checkpoint test commands give students a false pass.
  - The starter never fails these tests "for the right reason", because it is never tested. If it were, the failures
    would be the right ones: `ScriptExhausted` for the four stop tests, and the tool list for `agent_calls_tool`.
  - `test_state_persists_across_turns` and `test_store_error_reaches_model_as_tool_result` pass on the untouched
    starter too. The starter already provides `get_order` and the history, so the "keeps conversation state" part
    of obj1 does not measure anything the student built.
- **Fix:**
  - Parametrize the objective tests over the implementation package, for example a fixture reading
    `CNIT300_IMPL=starter|solution`, defaulting to `starter` for students.
  - In CI, run `solution` (must pass) and `starter` with `pytest.mark.xfail(strict=True, raises=ScriptExhausted)` on
    the four stop tests and a tool-list assertion on `agent_calls_tool`. This proves the starter fails for the
    intended reason.
  - Change the checkpoint commands in §02–§06 to run against the starter.
  - Either add a student-built element to obj1's state test, or reword obj1 so it does not claim the student
    implements state.
- **Source:** the repository rule in `CLAUDE.md` ("lab tests pass offline", tests prove the lab); `module.yaml`
  `assessed_by`.

### B2. `test_starter_imports_and_answers_order_question` fails once the student finishes the lab

- **Location:** `tests/test_lab.py`: `assert model.requests[0]["tools"] == ["get_order"]  # check_inventory is the
  student's TODO` and `assert text.count("TODO") >= 4`. In `content.md` §06, Checkpoint 06b: "The full test suite
  passes."
- **What is wrong:** After TODO (02), the starter offers `["get_order", "check_inventory"]`, so the first assert
  fails. A student who deletes the TODO comments also fails the second. The handout tells students the full suite
  passes, and it will not on correct work.
- **Fix:** Make the starter-shape checks CI-only, for example skipped unless `CNIT300_CI=1`, or run them against a
  frozen copy of the pristine starter. Keep only `imports and answers an order question` in the student-run suite.
- **Source:** the test file itself, together with `labs/starter/support_agent.py` (`return [get_order]` → student
  edits to `[get_order, check_inventory]`).

---

## Major

### M1. The built-in `limits` and `cancel_signal` of strands-agents 1.69.0 are not mentioned; one claim is misleading

- **Location:** `content.md` §01: "Nothing in the loop itself limits how many passes it makes. That is the problem
  this lab solves." §03–§05 build turn, token, and time limits by hand.
- **What is wrong:**
  - 1.69.0 ships per-invocation limits: `agent(prompt, limits={"turns": 6, "total_tokens": 2000})`. They stop
    with `result.stop_reason` set to `"limit_turns"` or `"limit_total_tokens"`, and no exception is raised.
  - 1.69.0 also ships cooperative cancellation for timeouts: a caller-owned `cancel_signal=threading.Event()` or
    `agent.cancel()`, with `stop_reason="cancelled"`.
  - Current good practice is to use the built-ins for turns, tokens, and timeouts, and hooks for custom policy such
    as a failure breaker. Students aiming at a professional cert should know the built-ins exist.
  - The hook-based stops end with `AgentResult.stop_reason == "end_turn"` (event_loop.py, cancel branch:
    `stop_reason = "end_turn"`). A caller cannot tell a forced stop from a normal finish without `agent.state`. The
    built-ins report a distinct `stop_reason`.
- **Fix:**
  - Reword the §01 sentence: "By default nothing limits the loop."
  - Add a short §06b or §07 subsection showing `limits=` and `cancel_signal=` and how each reports its stop.
  - Explain that the lab builds the limits as hooks to teach the hook lifecycle, and that production code should
    prefer the built-ins plus a custom hook for the breaker.
  - Optionally have `_record_stop` also be read from `result.stop_reason` where possible.
- **Source:** `strands/types/agent.py` `class Limits` (lines 154–199); `strands/agent/agent.py` `__call__`
  docstring for `limits` and `cancel_signal` (lines 982–997); docs "Agent Loop → Invocation Limits / Cancellation":
  https://strandsagents.com/docs/user-guide/sdk/agents/agent-loop/

### M2. `MaxIterations` and `Timeout` interact badly with model retries; the stop can fire on throttling, not on runaway behavior

- **Location:** `content.md` §03: "The simplest brake counts model calls per run." `stopping.py`
  `MaxIterations.before_model_call` (`self.calls += 1`). §07 "Design limits" lists only three limits.
- **What is wrong:**
  - In 1.69.0, `BeforeModelCallEvent` fires on every attempt inside the model retry loop, not once per model turn.
    The `while True:` loop in `_handle_model_execution` (event_loop.py ~628–857) re-enters on
    `AfterModelCallEvent.retry`.
  - The default `ModelRetryStrategy` retries throttling up to `max_attempts=6` with a 4 s initial and 240 s maximum
    backoff (agent.py line 375). Empty-tool-use responses are also retried.
  - Under Bedrock throttling, which is exactly what happens during the lesson's Black Friday rush, `MaxIterations(6)`
    can trip after one useful call plus five throttled attempts. It then logs `max_iterations` for what was really
    throttling.
  - `Timeout(30.0)` trips during backoff the same way, because it is checked at each retry attempt.
  - `MaxIterations` also increments for a call that a later-registered condition then cancels. That case is
    harmless only because the run ends.
  - The stop reason is wrong for the operator, and the ScriptedModel tests cannot reveal any of this.
- **Fix:**
  - Count completed model responses in `AfterModelCallEvent` when `stop_response is not None`, and check the count
    in `BeforeModelCallEvent`. Alternatively use `limits={"turns": N}`, which counts loop turns.
  - Add a §07 design limit: "retries count as calls unless you count responses."
  - Add a test with a model that raises `ModelThrottledException` once, using `retry_strategy` with zero delay, and
    assert the cap is not consumed by the retry.
  - This is also AIP-C01 Skill 2.4.3 material (exponential backoff), so it is worth teaching.
- **Source:** `strands/event_loop/event_loop.py` lines 626–857; `strands/agent/agent.py` lines 375 and 592–602;
  https://strandsagents.com/docs/user-guide/sdk/agents/agent-loop/

### M3. The "circuit breaker" is a per-run consecutive-failure counter, not the circuit-breaker pattern

- **Location:** `content.md` §06: "The breaker opens after `max_failures` tool failures in a row." `stopping.py`
  `CircuitBreaker` resets in `_start_run` on every `BeforeInvocationEvent`. Log text: "store calls failed in a
  row."
- **What is wrong:**
  - A circuit breaker keeps shared state across requests and has closed, open, and half-open states with a
    cool-down. This class forgets everything at the start of each customer message.
  - When the store API is down, every new ticket makes three more failing calls before stopping. That is the cost
    the pattern exists to prevent.
  - It counts every `status == "error"` result, including errors the model causes. Transcript B's `unknown_product`
    errors come from bad SKUs the model invented, not a store outage, yet they are logged as "store calls failed".
  - Under the default `ConcurrentToolExecutor` (agent.py line 618), "in a row" inside one batch depends on completion
    order. One model turn that issues three failing calls opens the breaker after a single model call.
  - AIP-C01 Skill 2.1.3 names "circuit breakers to mitigate failures". Students should leave with the real pattern.
- **Fix:**
  - Either rename the class (`ConsecutiveToolFailures`), or keep the name and add a short paragraph naming the
    missing parts: shared state, open/half-open/cool-down, and per-dependency scope. Point forward to the module
    that implements them.
  - Count only availability errors, for example a `store_unavailable` code, separately from input errors.
  - Note the concurrent-executor ordering, or pass `tool_executor=SequentialToolExecutor()` for determinism.
- **Source:** `strands/agent/agent.py` line 618 (`ConcurrentToolExecutor()` default); AIP-C01 Domain 2, Skill 2.1.3:
  https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01-domain2.html; pattern
  definition (AWS Prescriptive Guidance, circuit breaker):
  https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/circuit-breaker.html

### M4. Wrong claim about tool exceptions (troubleshooting and §02)

- **Location:** `content.md` §10: "The circuit breaker never opens | The tool raised instead of returning
  `_store_error_result(err)`…". §02: "A tool should not let that exception escape…" and `_store_error_result`'s
  docstring "not a crash."
- **What is wrong:**
  - In 1.69.0, the `@tool` decorator catches every exception. It returns `{"status": "error", "content": [{"text":
    "Error: StoreError - <message>"}]}` (decorator.py lines 661–685).
  - A raising tool neither crashes the agent nor hides the failure from the breaker. The breaker still opens.
  - The troubleshooting advice sends students to the wrong cause and teaches a wrong model of Strands error
    handling.
- **Fix:**
  - Drop that cause from the troubleshooting row. The real causes are comparing the wrong key or value, or never
    incrementing.
  - In §02, give the real reason for `_store_error_result`: the model gets a stable machine-readable `code` and a
    curated `message` instead of an exception string. The pattern also avoids leaking exception text, such as
    internals or stack details from real APIs, to the model.
- **Source:** `strands/tools/decorator.py` lines 657–714; docs "Create custom tools → Custom Return Type":
  https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/

### M5. No AIP-C01 framing, though the course targets that exam

- **Location:** `content.md` (whole file) and `module.yaml`. Neither mentions AIP-C01.
- **What is wrong:**
  - This module is close to a direct match for AIP-C01 Skill 2.1.3: "Develop safeguarded AI workflows… stopping
    conditions… timeout mechanisms… IAM policies to enforce resource boundaries, circuit breakers". It also covers
    Skill 2.1.1 (Strands Agents, state management) and Skill 2.1.6 (Strands API custom behaviors, error handling).
  - The exam frames these controls with AWS services: Step Functions for stopping conditions, Lambda timeouts, and
    IAM boundaries. Students who only see in-process hooks will miss the service-level answers.
  - The exam guide puts agents in Domain 2 (26%) and cost in Domain 4 (12%). Cite these figures accurately if you
    use them.
- **Fix:** Add a short "On the exam" box mapping §03–§07 to Skills 2.1.3, 2.1.1, and 2.1.6, and §M2's retry issue to
  2.4.3. Add one paragraph contrasting in-process hooks with service-level guards: Step Functions state-machine
  `TimeoutSeconds` and Retry/Catch, Lambda function timeout, and IAM scoping of `bedrock:InvokeModel*`.
- **Source:** https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01.html and
  https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01-domain2.html

---

## Minor

### m1. One reference URL is a 404; the others resolve but are not canonical, and none documents the two fields the lab depends on

- **Location:** `content.md` §11.
- **What is wrong:**
  - `https://strandsagents.com/latest/documentation/docs/user-guide/concepts/tools/python-tools/` returns
    **HTTP 404**.
  - The agent-loop, state, and hooks URLs load. Their pages identify the canonical paths as
    `/docs/user-guide/sdk/agents/...`.
  - The Hooks page does not document `BeforeModelCallEvent.cancel` or `AfterToolsEvent.end_turn`. Its cancel
    example uses `BeforeNodeCallEvent`.
- **Fix:** Replace the four links with:
  - https://strandsagents.com/docs/user-guide/sdk/agents/agent-loop/
  - https://strandsagents.com/docs/user-guide/sdk/agents/state/
  - https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/
  - https://strandsagents.com/docs/user-guide/sdk/agents/hooks/

  Keep the sentence pointing to `strands/hooks/events.py` as the authority for `cancel` and `end_turn`. That
  sentence is correct and necessary.
- **Source:** fetched 2026-12-05.

### m2. Callback ordering is only half explained

- **Location:** §03: "The first one to stop the run sets `event.cancel`, and the rest leave it alone."
- **What is wrong:** This holds for `BeforeModelCallEvent`, whose callbacks run in registration order. `AfterToolsEvent`,
  `AfterToolCallEvent`, and `AfterModelCallEvent` run callbacks in **reverse** registration order
  (`should_reverse_callbacks = True`). A second `end_turn` condition registered later would win, not lose. Quiz Q8's
  real answer is also not the `event.cancel` guard. The breaker ends the run at `AfterToolsEvent`, so no further
  `BeforeModelCallEvent` fires.
- **Fix:** Add one sentence on reverse ordering for After* events. Make the Q8 answer key say the run ended before
  any `BeforeModelCallEvent`.
- **Source:** `strands/hooks/events.py` lines 195–217, 268–314, 355–406; Hooks docs ("After event callbacks run in
  reverse registration order").

### m3. Cost framing: tokens are not dollars, and the overshoot is partly avoidable

- **Location:** §04: "A token budget limits what the store pays for." §07: "the cost of that call is known only
  after it returns."
- **What is wrong:**
  - On Bedrock, output tokens cost several times more than input tokens. Cached-input reads and writes are priced
    separately and reported as `cacheReadInputTokens` and `cacheWriteInputTokens`. A `totalTokens` budget is a proxy
    for cost, not a spend cap.
  - In 1.69.0, `BeforeModelCallEvent.projected_input_tokens` gives an estimate of the next call's input before it is
    sent. The input side of the overshoot can be checked in advance. Only output is unknown, and it is bounded by
    the model's `max_tokens`.
- **Fix:**
  - Add a sentence on price weighting, and optionally weight output tokens in `TokenBudget`.
  - Mention `projected_input_tokens` plus `max_tokens` as the way to bound the next call before making it.
  - §07 currently uses exactly Transcript A's numbers (1,900 → 2,750), which gives away quiz Q3. Change the example
    figures.
- **Source:** `strands/hooks/events.py` lines 331–340; Amazon Bedrock pricing: https://aws.amazon.com/bedrock/pricing/

### m4. Customer-facing stop text leaks internal limits and enters the conversation history

- **Location:** `_record_stop` returns `f"[stopped: {reason.value}] {detail} A Stout Store teammate will follow up."`,
  with details such as "Used 1000 of 1000 tokens." and "Reached 6 model calls."
- **What is wrong:**
  - The text that §03 calls "what the customer sees" exposes internal budgets and limits to end users.
  - It is also appended to `agent.messages` as an assistant turn (event_loop.py cancel branch, and lines 1180–1189
    for `end_turn`), so the model reads it on the customer's next message.
- **Fix:** Log `detail`, return a neutral customer message, and keep the reason in `agent.state`. Add one sentence
  noting that the stop message becomes part of the history.
- **Source:** `strands/event_loop/event_loop.py` lines 669–699 and 1180–1196.

### m5. `test_timeout_uses_real_clock_by_default` does not test what its name says

- **Location:** `tests/test_lab.py`: `stopping.Timeout(seconds=0.0)`, then `assert model.calls == 0`.
- **What is wrong:** With a zero limit, `elapsed >= 0` is true for any clock, including a broken or fake one. The
  test proves the stop fires before the first call, not that `time.monotonic` is the default.
- **Fix:** Add `assert stopping.Timeout().clock is time.monotonic`, or rename the test to
  `test_zero_timeout_stops_before_first_call`.
- **Source:** the test itself.

### m6. Live smoke test: cost, permissions, and model ID guidance are not bounded

- **Location:** §09: "uses your own AWS login, costs a few cents at most". `test_live_bedrock_smoke`:
  `CNIT300_BEDROCK_MODEL_ID=<a model id enabled in your account>`.
- **What is wrong:**
  - The cost depends on the model the student picks, which is unbounded. The worst case is about 4 calls, 6,000
    tokens plus one call of overshoot, and `max_tokens=512`.
  - The required IAM action is not stated. `BedrockModel` streams by default, so it needs
    `bedrock:InvokeModelWithResponseStream`. No region is stated.
  - Many current models require an inference-profile ID (for example `us.` prefixed IDs), not a base model ID.
  - The assertion `... or stop_reason(agent) is not None` passes even if the agent was stopped before answering.
    This is acceptable only because the test is ungraded.
- **Fix:**
  - Name a recommended low-cost model or inference profile and a region, and state the worst-case token bound and
    the resulting dollar ceiling at that model's price.
  - List the single IAM action needed, scoped to that model or profile ARN.
  - Say how to sign in (`aws login` or IAM Identity Center, per course policy). Use no access keys.
- **Source:** Bedrock pricing https://aws.amazon.com/bedrock/pricing/; Bedrock IAM actions:
  https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonbedrock.html; inference profiles:
  https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html

### m7. Tool-result auto-detection pitfall worth one sentence

- **Location:** §02, "Structured errors".
- **What is wrong:** The `@tool` decorator treats **any** returned dict that has both `"status"` and `"content"` keys
  as a ToolResult and passes it through unchanged (decorator.py line 689). Store records already use `"status"` (the
  order status). If a record ever gains a `"content"` field, the model receives a malformed result.
- **Fix:** Note the rule when introducing `_store_error_result`, or wrap business data explicitly as
  `{"status": "success", "content": [{"json": data}]}`.
- **Source:** `strands/tools/decorator.py` lines 687–714.

### m8. "The conversation keeps growing across runs" omits the default conversation manager

- **Location:** §07, "Limits reset per run". §08 Q5's premise: "each model call resends the whole conversation".
- **What is wrong:** `Agent` uses a sliding-window conversation manager by default, which trims old messages. Growth
  is real but bounded, and it does not account for cost on its own.
- **Fix:** Add a clause such as "…until the agent's conversation manager trims it". It is fine to leave the details
  to a later module.
- **Source:** https://strandsagents.com/docs/user-guide/sdk/agents/agent-loop/ (context management section)

### m9. `module.yaml` lists software the module does not use

- **Location:** `module.yaml` `software: - mcp 2.3.0`.
- **What is wrong:** No lab file imports MCP.
- **Fix:** Remove it, or note that it is installed for later modules.

---

## Verified correct (no action)

- **Hook fields:** `BeforeModelCallEvent.cancel` (str → assistant text, stop `end_turn`), `AfterToolsEvent.end_turn`
  (str → final assistant text, no further model call), `AfterModelCallEvent.stop_response`, which is `None` on model
  failure, and `AfterToolCallEvent.result` as a ToolResult dict all match `strands/hooks/events.py` and
  `event_loop.py`.
- **Usage:** usage is attached as `message["metadata"]["usage"]` before `AfterModelCallEvent` (event_loop.py lines
  771–788). The cancel path's message carries no metadata, so `TokenBudget` safely adds 0.
- **Metrics:** `event_loop_metrics.accumulated_usage` accumulates across invocations (`telemetry/metrics.py`,
  "across all requests"). `TokenBudget.used` resets per run, as §07 says.
- **Arithmetic:** the checkpoint figures are correct: 720 tokens / 4 calls; `max_iterations 3`; `token_budget 2`
  ("Used 1000 of 1000"); `token_budget 6` at 180 per call; `timeout 0`; `circuit_open 3`; the FakeClock trace
  (0/4/8/12 s → 2 calls); and 06b's `max_iterations` after 6 calls. Transcripts A–C are internally consistent with
  the stated rules.
- **Security:** no secrets in the module (the test scans for them); the lab is offline by default with a network
  guard in `test_demo_runs_offline`. The live test is opt-in and uses the student's own login.
- **Cleanup:** cleanup is accurate. No AWS resources are created; env-var removal is given.
