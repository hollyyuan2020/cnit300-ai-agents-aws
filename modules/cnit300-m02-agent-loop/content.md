# Module 2: The Support Agent Loop and Its Stopping Conditions, Offline

It is the Monday after Black Friday at Stout Store. The support inbox has two kinds of message
in it, hundreds of times over: "Where is my order?" and "Is the Stout Cap back in stock?" The
Stout Cap sold out on Friday, and customers keep asking. Your manager wants a support agent
answering these tickets before the next sale. She also has one firm condition. Last month a
prototype agent at a partner shop kept calling the same tool for twenty minutes and used up a
week of model spend in one afternoon. "Whatever you build," she says, "it has to know when to
stop, and it has to tell me why it stopped."

In this lab you build that agent and its brakes.

**Cost: $0.** The lab runs fully offline, on a simulated Stout Store and a simulated model. You
do not need an AWS account, nothing is deployed, and nothing is billed. Plan on about three
hours.

## 00 What you will build

You will build a Strands support agent that answers order-status and stock questions by calling
two Python function tools on the simulated store. Then you will add four stopping conditions as
Strands hooks. Each one ends a run with its own logged reason.

| Component | File | Role |
|---|---|---|
| Simulated Stout Store | `labs/stout_store.py` | In-memory store with seed data: products, orders, customers. "Today" is fixed at 2026-11-30. |
| Simulated model | `labs/sim_model.py` | `ScriptedModel` replays a script of model turns and reports token usage like a real model. |
| Support agent | `labs/starter/support_agent.py` | A Strands `Agent` with the `get_order` and `check_inventory` tools. You add `check_inventory`. |
| Stopping conditions | `labs/starter/stopping.py` | `MaxIterations`, `TokenBudget`, `Timeout`, `CircuitBreaker`, each a Strands `HookProvider`. You write the bodies. |
| Reference solution | `labs/solution/` | The finished lab. It is the checkpoint the next module starts from. |
| Lab tests | `tests/test_lab.py` | Offline pytest checks of the behavior your code must match. |

**Starting checkpoint (checkpoint 00):** the simulated Stout Store API with seed data and a
simulated model. The starter agent already answers order questions with `get_order`. You edit
only the two files in `labs/starter/`. Each `TODO` names the section of this handout that
covers it.

Set up once, from the repository root. The requirements file pins `strands-agents==1.69.0`.

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Run lab code from `modules/cnit300-m02-agent-loop/labs`. Run tests from
`modules/cnit300-m02-agent-loop`.

## 01 The agent loop, on a simulated model

### What an agent loop is

An agent is a model, a set of tools, and a loop. Each pass through the loop works like this:

1. **Model turn.** The agent sends the conversation and the tool descriptions to the model.
2. **Tool call.** If the model asks for a tool, its reply contains a `toolUse` block with the
   tool's name and arguments.
3. **Tool result.** The agent runs the tool and appends a `toolResult` block to the
   conversation.
4. **Repeat.** The agent calls the model again with the longer conversation. The loop ends when
   the model replies with text instead of a tool call.

Strands runs this loop for you when you call `agent("...")`. Nothing in the loop itself limits
how many passes it makes. That is the problem this lab solves.

Run the finished demo:

```powershell
cd modules\cnit300-m02-agent-loop\labs
python -m solution.support_agent
```

```text
Customer: Where is my order 1042?
Agent:    Order 1042 shipped on Nov 28 (tracking 1Z999AA10000001042) and should arrive Dec 2.
          stop reason: finished
Customer: Is the Stout Cap back in stock?
Agent:    The Stout Cap is sold out; it is due back in stock on Dec 15.
          stop reason: finished
Model calls: 4   Tokens used: 720
```

To see the loop itself, print the conversation the agent keeps in `agent.messages`:

```powershell
python -c "import json; from sim_model import ScriptedModel; from solution.support_agent import build_support_agent; m = ScriptedModel([{'tool': 'get_order', 'input': {'order_id': '1042'}}, {'text': 'Order 1042 shipped on Nov 28.'}]); a = build_support_agent(m); a('Where is my order 1042?'); print(json.dumps(a.messages, indent=1))"
```

Trimmed, the transcript has four messages, one for each step of the loop:

```text
user       text:       "Where is my order 1042?"
assistant  toolUse:    {toolUseId: "tooluse_1", name: "get_order", input: {order_id: "1042"}}
user       toolResult: {toolUseId: "tooluse_1", status: "success",
                        content: [{text: "{\"order_id\": \"1042\", ... \"status\": \"shipped\", ...
                                          \"tracking\": \"1Z999AA10000001042\", ...}"}]}
assistant  text:       "Order 1042 shipped on Nov 28."
```

Read it as the loop. Model turn 1 returns a tool call, not an answer. The agent runs
`get_order` and adds the result as a `user` message. Model turn 2 sees the question, the call,
and the result, and answers in text, so the loop ends. One question cost two model calls. The
demo asks two questions, so it makes four calls.

### Why the lab is offline: the simulated model

`ScriptedModel` implements the Strands `Model` interface. It does not call Amazon Bedrock. It
replays a list of turns. Each turn is either a tool call, `{"tool": ..., "input": {...}}`, or a
final answer, `{"text": ...}`. The demo's script is:

```python
    model = ScriptedModel([
        {"tool": "get_order", "input": {"order_id": "1042"}},
        {"text": "Order 1042 shipped on Nov 28 (tracking 1Z999AA10000001042) and should arrive Dec 2."},
        {"tool": "check_inventory", "input": {"sku": "CAP"}},
        {"text": "The Stout Cap is sold out; it is due back in stock on Dec 15."},
    ])
```

This has three consequences for the lab:

- **It costs nothing and needs no account.** You can run a runaway agent fifty times without
  spending a cent.
- **It is deterministic.** The same script gives the same transcript every time, so a test can
  assert the exact number of model calls.
- **It reports usage.** Each call reports 150 input and 30 output tokens by default (180 total,
  which is why the demo shows 720 tokens for 4 calls). You can change both numbers, so token
  budgets can be tested.

The model is scripted, but the agent is real. Strands runs the actual loop, calls your actual
tools, and fires your actual hooks. To build a runaway agent, `sim_model.loop_forever(tool,
input, n)` returns a script of the same tool call repeated `n` times. If the agent asks for
more turns than the script holds, the model raises `ScriptExhausted`.

**Checkpoint 01.** The demo prints `Model calls: 4   Tokens used: 720`, and you can point to
the model turn, tool call, and tool result in the transcript.

## 02 The store tools, structured errors, and state

### Function tools

A Strands function tool is a Python function decorated with `@tool`. Strands builds the tool's
schema from the type hints, and the model reads the docstring to decide when to call the tool
and what to pass. The tools are created inside `make_store_tools(store)`, so they are bound to
one store instance and each test gets a fresh store.

### Structured errors

The store raises `StoreError` when a business rule says no. For example, `get_order("9999")`
raises it with the code `unknown_order`. A tool should not let that exception escape. It should
hand the error back to the model as a tool result, so the model can explain the problem to the
customer or ask for a corrected order id:

```python
def _store_error_result(err: StoreError) -> dict:
    """A StoreError as a tool result the model can read (status "error"), not a crash."""
    return {"status": "error", "content": [{"json": err.to_dict()}]}
```

The model then sees `{"error": "unknown_order", "message": "No order '9999'. Order ids are 4
digits, like 1042."}`. The stable `code` is for programs and the `message` is for the model and
the customer. The `"status": "error"` field matters later: the circuit breaker in section 06
counts tool results with that status.

### Task 02: add `check_inventory`

Fill in `TODO (02)` in `labs/starter/support_agent.py`. Add a second tool after `get_order`,
following the same pattern:

```python
    @tool
    def check_inventory(sku: str) -> dict:
        """Check whether a product is in stock, and its restock date if it is sold out.

        Args:
            sku: The product SKU: TSHIRT, MUG, NOTEBOOK, CAP, USB, or HEADPHONES.
        """
        try:
            return store.check_inventory(sku)
        except StoreError as err:
            return _store_error_result(err)
```

Return both tools: `return [get_order, check_inventory]`. Then finish the `TODO (02)` items in
`demo()`: add the two scripted turns for the Stout Cap question and add the question itself to
`questions`.

### State across turns

`build_support_agent` creates one `Agent`. The agent keeps the conversation in
`agent.messages`, so a second call to `agent(...)` sends the whole earlier exchange to the
model. A customer can ask "When will it arrive?" without repeating the order number.

```python
def build_support_agent(model, store: StoutStore | None = None,
                        stop_conditions: list[StopCondition] | None = None) -> Agent:
    """One support agent. The Agent keeps the conversation (agent.messages) across turns."""
    store = store or StoutStore()
    if stop_conditions is None:
        stop_conditions = default_stopping_conditions()
    return Agent(model=model, tools=make_store_tools(store), system_prompt=SYSTEM_PROMPT,
                 hooks=list(stop_conditions), callback_handler=None)
```

The stopping conditions are passed as `hooks`. Each one is an object that registers callbacks
on the agent's lifecycle events. `callback_handler=None` turns off streaming output to the
console.

Run your starter demo, then the matching tests:

```powershell
python -m starter.support_agent
cd ..
python -m pytest tests -q -k "agent_calls_tool or state_persists or store_error_reaches_model"
```

**Checkpoint 02.** Your starter demo prints the same six answer lines as the solution demo in
section 01 and ends with `Model calls: 4   Tokens used: 720`. The three tests pass.

The lab tests import `labs/solution`, the reference your work is held to. They show the
behavior your code must match. The checkpoint commands in each section run **your** code in
`labs/starter`.

## 03 Iteration cap

### How a stop works

Every stopping condition in `stopping.py` follows the same pattern, using two hook events in
strands-agents 1.69.0:

- `BeforeModelCallEvent.cancel = "<text>"` skips the model call and ends the turn with
  `<text>` as the assistant's answer.
- `AfterToolsEvent.end_turn = "<text>"` ends the turn after the tools ran, without calling the
  model again.

Either way, `agent(...)` returns normally. Nothing raises. The text comes from `_record_stop`,
which logs the reason, saves it in `agent.state`, and returns the message the customer sees:

```python
def _record_stop(agent, reason: StopReason, detail: str) -> str:
    """Log the stop, save it in agent.state, and return the text the customer sees."""
    logger.warning("stop_reason=%s | %s", reason.value, detail)
    agent.state.set(STATE_KEY, reason.value)
    return f"[stopped: {reason.value}] {detail} A Stout Store teammate will follow up."
```

The four reasons are distinct members of `StopReason`: `max_iterations`, `token_budget`,
`timeout`, and `circuit_open`. The caller reads the reason with `stop_reason(agent)`. It
returns `None` if the run finished on its own.

### Task 03: `MaxIterations`

The simplest brake counts model calls per run. Fill in `TODO (03)` in
`MaxIterations.before_model_call`:

```python
    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        if event.cancel:                         # another condition already stopped the run
            return
        if self.calls >= self.max_calls:
            event.cancel = _record_stop(event.agent, StopReason.MAX_ITERATIONS,
                                        f"Reached {self.max_calls} model calls.")
            return
        self.calls += 1
```

The first check matters when several conditions are registered. They all handle the same
`BeforeModelCallEvent`. The first one to stop the run sets `event.cancel`, and the rest leave it
alone, so exactly one reason is logged.

Check your code from `labs/` with a runaway script of 50 identical stock checks and a cap of 3:

```powershell
python -c "from sim_model import ScriptedModel, loop_forever; from stout_store import StoutStore; from starter.support_agent import build_support_agent; from starter.stopping import MaxIterations; m = ScriptedModel(loop_forever('check_inventory', {'sku': 'CAP'}, 50)); a = build_support_agent(m, StoutStore(), [MaxIterations(3)]); print(a('Keep checking!')); print(a.state.get('stop_reason'), m.calls)"
```

Then, from the module folder:

```powershell
python -m pytest tests -q -k stops_at_max_iterations
```

**Checkpoint 03.** The log line reads `stop_reason=max_iterations | Reached 3 model calls.`, the
answer starts with `[stopped: max_iterations]`, and the last line is `max_iterations 3`. The
script still holds 47 unused turns. The agent stopped. It did not run out of script.

## 04 Token budget

An iteration cap limits calls, but calls are not equally expensive. Each model call resends the
whole conversation, so on a real model later calls use more input tokens than early ones. A
token budget limits what the store pays for.

### Task 04: `TokenBudget`

`TokenBudget` uses two hooks. After each model call it adds the reported usage. Before each
model call it checks the total. Fill in both halves of `TODO (04)`:

```python
    def after_model_call(self, event: AfterModelCallEvent) -> None:
        if event.stop_response is None:          # the model call failed: nothing to count
            return
        usage = event.stop_response.message.get("metadata", {}).get("usage", {})
        self.used += usage.get("totalTokens", 0)
```

```python
    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        if not event.cancel and self.used >= self.max_tokens:
            event.cancel = _record_stop(event.agent, StopReason.TOKEN_BUDGET,
                                        f"Used {self.used} of {self.max_tokens} tokens.")
```

Check it with a model that reports 500 tokens per call (400 in, 100 out) and a budget of 1,000:

```powershell
python -c "from sim_model import ScriptedModel, loop_forever; from stout_store import StoutStore; from starter.support_agent import build_support_agent; from starter.stopping import TokenBudget; m = ScriptedModel(loop_forever('check_inventory', {'sku': 'CAP'}, 50), input_tokens=400, output_tokens=100); a = build_support_agent(m, StoutStore(), [TokenBudget(1000)]); print(a('Keep checking!')); print(a.state.get('stop_reason'), m.calls)"
```

```powershell
python -m pytest tests -q -k stops_at_token_budget
```

**Checkpoint 04.** The log reads `Used 1000 of 1000 tokens.` and the last line is
`token_budget 2`.

Now run the same command without `input_tokens=400, output_tokens=100`, so each call reports
the default 180 tokens. Five calls use 900 tokens, which is under the budget, so call 6 is
allowed. After call 6 the run has used 1,080 tokens, and the budget stops it before call 7. The
last line is `token_budget 6`. Section 07 explains why the budget was overshot.

## 05 Timeout

During a sale the store API slows down, and a customer will not wait two minutes for an
answer. A wall-clock timeout bounds how long one run may take.

### Task 05: `Timeout`

`Timeout.reset` records the start time when a run begins. Before each model call, compare the
elapsed time with the limit. Fill in `TODO (05)`:

```python
    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        elapsed = self.clock() - self.started
        if not event.cancel and elapsed >= self.seconds:
            event.cancel = _record_stop(event.agent, StopReason.TIMEOUT,
                                        f"Ran {elapsed:.1f}s; the limit is {self.seconds:.1f}s.")
```

The clock is a constructor argument, `time.monotonic` by default. Tests pass a fake clock so
they never sleep. In `test_stops_at_timeout`, each clock read advances time by 4 seconds and
the limit is 10. The run starts at 0 s. The checks before calls 1 and 2 read 4 s and 8 s, so
both calls run. The check before call 3 reads 12 s and stops the run, so `model.calls == 2`.

Check your code with a zero-second limit, which must stop the run before the first model call:

```powershell
python -c "from sim_model import ScriptedModel, loop_forever; from stout_store import StoutStore; from starter.support_agent import build_support_agent; from starter.stopping import Timeout; m = ScriptedModel(loop_forever('check_inventory', {'sku': 'CAP'}, 50)); a = build_support_agent(m, StoutStore(), [Timeout(seconds=0.0)]); print(a('Keep checking!')); print(a.state.get('stop_reason'), m.calls)"
```

```powershell
python -m pytest tests -q -k "stops_at_timeout or timeout_uses_real_clock"
```

**Checkpoint 05.** The last line is `timeout 0`. Both tests pass.

## 06 Circuit breaker

The first three conditions stop an agent that does too much. The circuit breaker stops an agent
that keeps failing. If the store API returns errors several times in a row, more calls will
not help, and each retry costs another model call. The breaker opens after `max_failures` tool
failures in a row. One successful tool call resets the count.

### Task 06: `CircuitBreaker`

The breaker uses two events. `AfterToolCallEvent` fires once per tool call and carries the tool
result. `AfterToolsEvent` fires once after all the tools in a model turn have run. Fill in both
halves of `TODO (06)`:

```python
    def after_tool_call(self, event: AfterToolCallEvent) -> None:
        if event.result.get("status") == "error":
            self.failures += 1
            logger.info("tool=%s failed (%d in a row)", event.tool_use["name"], self.failures)
        else:
            self.failures = 0
```

```python
    def after_tools(self, event: AfterToolsEvent) -> None:
        if not event.end_turn and self.failures >= self.max_failures:
            event.end_turn = _record_stop(event.agent, StopReason.CIRCUIT_OPEN,
                                          f"{self.failures} store calls failed in a row.")
```

The breaker stops the run with `end_turn`, not `cancel`. It acts right after the third failing
tool call, so the model is never called a fourth time. This depends on section 02: the tools
turn `StoreError` into results with `"status": "error"`, and that status is what the breaker
counts.

Check it with an agent that keeps looking up an order that does not exist:

```powershell
python -c "from sim_model import ScriptedModel, loop_forever; from stout_store import StoutStore; from starter.support_agent import build_support_agent; from starter.stopping import CircuitBreaker; m = ScriptedModel(loop_forever('get_order', {'order_id': '9999'}, 50)); a = build_support_agent(m, StoutStore(), [CircuitBreaker(3)]); print(a('Where is order 9999? Try again until it works.')); print(a.state.get('stop_reason'), m.calls)"
```

```powershell
python -m pytest tests -q -k circuit_breaker
```

**Checkpoint 06.** The last line is `circuit_open 3`. Both circuit-breaker tests pass,
including `test_circuit_breaker_resets_on_success`. In that test the agent makes two failing
calls, one success, and two more failures, and the run finishes normally.

### All four together

The agent's defaults combine all four conditions:

```python
def default_stopping_conditions() -> list[StopCondition]:
    """Sensible limits for one support question during the Black Friday rush."""
    return [MaxIterations(6), TokenBudget(2000), Timeout(30.0), CircuitBreaker(3)]
```

```powershell
python -m pytest tests -q -k "stop_reasons_are_distinct or default_conditions"
python -m pytest tests -q
```

**Checkpoint 06b.** A runaway stock check under the defaults stops with `max_iterations` after
6 calls. At 180 tokens per call, 6 calls use 1,080 tokens, which is well under the 2,000-token
budget. The full test suite passes. The live smoke test shows as skipped.

## 07 Design limits

The code documents three limits. Know them, because each one shapes what these brakes can and
cannot promise the store manager.

**Limits reset per run.** Every condition clears its counters on `BeforeInvocationEvent`, which
fires at the start of each `agent(...)` call:

```python
    def _start_run(self, event: BeforeInvocationEvent) -> None:
        event.agent.state.set(STATE_KEY, None)
        self.reset()
```

A "run" is one customer message. The conversation keeps growing across runs (section 02), but
the budget starts fresh each time. A customer who sends "any news?" twenty times gets twenty
full budgets. `agent.event_loop_metrics.accumulated_usage` keeps adding across runs, and
`TokenBudget.used` does not. A cap per conversation or per customer would need its own counter,
one that does not reset.

**The token budget can overshoot by one model call.** The budget is checked before a call, but
the cost of that call is known only after it returns. If 1,900 of 2,000 tokens are used, the
next call is allowed. If that call costs 850 tokens, the run ends at 2,750. Section 04 showed
the same effect at small scale: 1,080 of 1,000. Set the budget below the real ceiling by at
least the size of your largest expected call.

**The timeout is checked before model calls.** `Timeout` never interrupts work in progress. A
slow model response or a hung tool call runs to completion, and the timeout trips only at the
next model call. A run can exceed its limit by one model call plus the tools that follow it. A
hard limit on a single store API call belongs in the tool itself, which module 3 adds.

## 08 Quiz: runaway transcript

Answer in `quiz-runaway.md`. Show your arithmetic. Assume the default limits from section 06:
`MaxIterations(6)`, `TokenBudget(2000)`, `Timeout(30.0)`, `CircuitBreaker(3)`, registered in
that order. These transcripts come from a real model, so token counts vary per call.

**Transcript A.** A teammate deployed the agent with `stop_conditions=[]` by mistake. Ticket
#5531, Black Friday:

```text
Customer: "Is the Stout Cap back in stock? Keep checking until it is."

step  t (s)  event                                                     tokens  run total
  1    0.0   model call 1 -> toolUse check_inventory {"sku": "CAP"}       250        250
  2    1.8   toolResult success {"in_stock": false, "inventory": 0, "restock_date": "2026-12-15"}
  3    1.9   model call 2 -> toolUse check_inventory {"sku": "CAP"}       400        650
  4    3.9   toolResult success (same result)
  5    4.0   model call 3 -> toolUse check_inventory {"sku": "CAP"}       550      1,200
  6    6.1   toolResult success (same result)
  7    6.2   model call 4 -> toolUse check_inventory {"sku": "CAP"}       700      1,900
  8    8.4   toolResult success (same result)
  9    8.5   model call 5 -> toolUse check_inventory {"sku": "CAP"}       850      2,750
 10   10.8   toolResult success (same result)
 11   10.9   model call 6 -> toolUse check_inventory {"sku": "CAP"}     1,000      3,750
 12   13.3   toolResult success (same result)
 13   13.4   model call 7 -> toolUse check_inventory {"sku": "CAP"}     1,150      4,900
 ...
 41   71.0   model call 21 -> toolUse check_inventory {"sku": "CAP"}    3,250     36,750
           (an operator stopped the process)
```

1. Would the circuit breaker have opened at any point? Explain using the tool results.
2. Which stopping condition should have ended this run first, and before which step? Show the
   check that trips.
3. How many tokens would the run have used when it stopped? By how much would it have exceeded
   the budget, and which design limit from section 07 explains the overshoot?
4. If `TokenBudget` were removed, which condition would stop the run next, and before which
   step? Would `Timeout(30.0)` ever have been reached first?
5. The tokens per call rise from 250 to 3,250. Explain why, using what you saw in
   `agent.messages` in section 01.

**Transcript B.** Same agent, a different customer:

```text
Customer: "Is the Stout Cap back? Also, where is order 1044?"

step  event
  1   model call 1 -> toolUse check_inventory {"sku": "STOUT CAP"}
  2   toolResult error {"error": "unknown_product", "message": "No product with SKU 'STOUT CAP'."}
  3   model call 2 -> toolUse check_inventory {"sku": "Stout Cap"}
  4   toolResult error {"error": "unknown_product", "message": "No product with SKU 'Stout Cap'."}
  5   model call 3 -> toolUse get_order {"order_id": "1044"}
  6   toolResult success {"order_id": "1044", "status": "placed", ...}
  7   model call 4 -> toolUse check_inventory {"sku": "STOUT_CAP"}
  8   toolResult error {"error": "unknown_product", ...}
  9   model call 5 -> toolUse check_inventory {"sku": "cap stout"}
 10   toolResult error {"error": "unknown_product", ...}
 11   model call 6 -> toolUse check_inventory {"sku": "STOUTCAP"}
 12   toolResult error {"error": "unknown_product", ...}
 13   model call 7 -> ...
```

6. Give the circuit breaker's failure count after each tool result. Why does it not open after
   step 4?
7. After which step does the breaker open, and what happens in place of step 13?
8. `MaxIterations(6)` would also stop this run before model call 7. Which reason is logged, and
   why only one?
9. The `unknown_product` message does not list the valid SKUs. Propose one change to the tool's
   error result that would have helped the model recover by step 3.

**Transcript C.** A customer sends "Any news on the cap?" once a minute for 15 minutes. Each run
makes 2 model calls (one `check_inventory`, one answer) and uses about 600 tokens.

10. Does any stopping condition trip? How many tokens does the conversation use in total? Name
    the design limit involved and describe the counter you would add to cap it.

## 09 Cleanup

There is nothing in AWS to delete. This lab creates no AWS resources. The store and the model
live in memory and disappear when each Python process exits. To reset your environment, close
the terminal or run `deactivate` to leave the virtual environment. Keep `.venv`, because module 3
uses it.

The test file has an optional, ungraded live smoke test on Amazon Bedrock. It is off by default.
If you choose to run it, it uses your own AWS login, costs a few cents at most, and creates no
AWS resources, so there is still nothing to clean up. Clear the variables afterward:

```powershell
Remove-Item Env:CNIT300_LIVE, Env:CNIT300_BEDROCK_MODEL_ID -ErrorAction SilentlyContinue
```

## 10 Troubleshooting

| Symptom | Check |
|---|---|
| `ModuleNotFoundError: No module named 'sim_model'` or `'starter'` | Run lab commands from `labs/`, and tests from the module folder. |
| `ModuleNotFoundError: No module named 'strands'` | Activate `.venv` and run `pip install -r requirements.txt` from the repository root. |
| `ScriptExhausted: script has no turn 51` | No condition stopped the run. The TODO body is still `pass`, or it never sets `event.cancel` or `event.end_turn`. |
| `ScriptExhausted` in your demo | Section 02: you added a question to `questions` but not its two scripted turns. |
| The run stops but `stop_reason` prints `None` | You set `event.cancel` to your own string instead of the return value of `_record_stop`. |
| Two `stop_reason=` warnings for one run | A condition does not check `event.cancel` (or `event.end_turn`) before stopping. |
| `MaxIterations(3)` stops after 2 or 4 calls | Compare with `>=`, and increment only when the call is allowed. |
| `TokenBudget` never trips | `after_model_call` does not add `totalTokens` to `self.used`, or it reads the wrong key. |
| The circuit breaker opens despite a success in between | `after_tool_call` must reset `self.failures = 0` on any non-error result. |
| The circuit breaker never opens | The tool raised instead of returning `_store_error_result(err)`, or you compared `status` with something other than `"error"`. |
| The model never offers `check_inventory` | It is missing from the list `make_store_tools` returns. |

## 11 Official references

Check the version: this lab pins strands-agents 1.69.0. The docs track the latest release, so
names can differ from what you see here. When they differ, the pinned package's source is
authoritative. The hook events used here are defined in `strands/hooks/events.py`.

- Agent loop: https://strandsagents.com/latest/documentation/docs/user-guide/concepts/agents/agent-loop/
- Agent state: https://strandsagents.com/latest/documentation/docs/user-guide/concepts/agents/state/
- Python tools: https://strandsagents.com/latest/documentation/docs/user-guide/concepts/tools/python-tools/
- Hooks: https://strandsagents.com/latest/documentation/docs/user-guide/concepts/agents/hooks/

## 12 Submission

Submit:

- `labs/starter/support_agent.py` with `TODO (02)` done.
- `labs/starter/stopping.py` with `TODO (03)` through `TODO (06)` done.
- `checkpoints.txt`: the output of your starter demo (section 02) and of the checkpoint commands
  in sections 03 to 06.
- `quiz-runaway.md`: your answers to the section 08 quiz.

When in doubt, go Stout!
