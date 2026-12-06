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
hours. An optional live check on Amazon Bedrock is described in section 09. It is ungraded and
costs a small, bounded amount.

## 00 What you will build

You will build a Strands support agent that answers order-status and stock questions by calling
two Python function tools on the simulated store. Then you will add four stopping conditions as
Strands hooks. Each one ends a run with its own logged reason.

| Component | File | Role |
|---|---|---|
| Simulated Stout Store | `labs/stout_store.py` | In-memory store with seed data: products, orders, customers. "Today" is fixed at 2026-11-30. |
| Store outage switch | `labs/store_outage.py` | `StoreOutage` wraps the store and makes its calls fail with `store_unavailable`, as a real API does when it is down. |
| Simulated model | `labs/sim_model.py` | `ScriptedModel` replays a script of model turns and reports token usage like a real model. |
| Support agent | `labs/starter/support_agent.py` | A Strands `Agent` with the `get_order` and `check_inventory` tools. You add `check_inventory` and resuming a saved conversation. |
| Stopping conditions | `labs/starter/stopping.py` | `MaxIterations`, `TokenBudget`, `Timeout`, `CircuitBreaker`, each a Strands `HookProvider`. You write the bodies. |
| Built-in limits demo | `labs/solution/builtin_limits.py` | The limits Strands ships, for comparison with the hooks you build. Not a TODO. |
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

### Which code the tests run: `CNIT300_IMPL`

The tests read the environment variable `CNIT300_IMPL` to choose the code they test.
`CNIT300_IMPL = "starter"` tests **your** code in `labs/starter`. `CNIT300_IMPL = "solution"`
tests the reference in `labs/solution`. When the variable is not set, the tests run the
solution, which is what CI does. Every checkpoint command in this handout sets the variable
first, so a command pasted into a new terminal still tests your work:

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k max_iterations
```

Until you finish a TODO, its tests fail. A stop test fails with `ScriptExhausted`, because
nothing stopped the runaway script. A finished starter passes the whole suite. A few tests are
CI-only checks on the untouched starter, and the live Bedrock test is opt-in. Both show as
skipped in your runs, which is expected.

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

Strands runs this loop for you when you call `agent("...")`. By default nothing limits the
loop. It keeps making passes for as long as the model keeps asking for tools. Strands 1.69.0
has built-in limits you can switch on (section 06). This lab first builds its own limits as
hooks.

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
                        content: [{json: {order_id: "1042", ..., status: "shipped", ...,
                                          tracking: "1Z999AA10000001042", ...}}]}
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

## 02 The store tools, structured results, and state

### Function tools

A Strands function tool is a Python function decorated with `@tool`. Strands builds the tool's
schema from the type hints, and the model reads the docstring to decide when to call the tool
and what to pass. The tools are created inside `make_store_tools(store)`, so they are bound to
one store instance and each test gets a fresh store.

### Structured results

Each tool returns a tool result: a dict with a `status` of `"success"` or `"error"` and a
`content` list. The `@tool` decorator treats **any** returned dict that has both a `"status"`
key and a `"content"` key as a finished tool result and passes it through unchanged. Store
records already have a `"status"` key, the order status. If a record ever gained a `"content"`
field, the model would receive a malformed result. So the tools wrap store data explicitly:

```python
def _store_result(data: dict) -> dict:
    """Store data as an explicit success tool result.

    The @tool decorator passes any returned dict with both "status" and "content" keys through
    unchanged as a tool result. Store records already have a "status" (the order status), so we
    wrap them ourselves rather than rely on that guess.
    """
    return {"status": "success", "content": [{"json": data}]}
```

The store raises `StoreError` when it cannot answer. For example, `get_order("9999")` raises it
with the code `unknown_order`. If the tool let that exception escape, the agent would not
crash. The `@tool` decorator catches every exception and returns an error result whose text is
`Error: StoreError - <message>`. The model would still see the failure. The tools catch the
error themselves for three reasons:

- **A stable code.** The model and your code get a machine-readable `error` code such as
  `unknown_order` to act on, not an exception string.
- **A curated message.** The `message` is written for the model and the customer. It says what
  to do next.
- **No leaked internals.** Exception text from a real API can carry hostnames, query details,
  or stack information. None of it should reach the model.

```python
def _store_error_result(err: StoreError) -> dict:
    """A StoreError as an error tool result: a stable `error` code and a curated `message`.

    (A tool that raised would not crash the agent: @tool turns the exception into an error
    result. But the model would get an exception string instead of a code it can act on, and
    real APIs can leak internal detail in exception text.)
    """
    return {"status": "error", "content": [{"json": err.to_dict()}]}
```

The model then sees `{"error": "unknown_order", "message": "No order '9999'. Order ids are 4
digits, like 1042."}`. The codes matter again in section 06. The circuit breaker tells
`store_unavailable` (the store is down) apart from `unknown_order` (the request was wrong).

### Task 02a: add `check_inventory`

Fill in the first `TODO (02)` in `labs/starter/support_agent.py`. Add a second tool after
`get_order`, following the same pattern:

```python
    @tool
    def check_inventory(sku: str) -> dict:
        """Check whether a product is in stock, and its restock date if it is sold out.

        Args:
            sku: The product SKU: TSHIRT, MUG, NOTEBOOK, CAP, USB, or HEADPHONES.
        """
        try:
            return _store_result(store.check_inventory(sku))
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

A support server does not always keep one agent object per ticket. It may build a new agent for
each incoming message and resume the ticket from a saved conversation. `build_support_agent`
takes that saved conversation as `history`.

### Task 02b: resume a saved conversation

Fill in the second `TODO (02)`, in `build_support_agent`. Pass the saved history to the agent
as `messages`, as a deep copy:

```python
def build_support_agent(model, store: StoutStore | None = None,
                        stop_conditions: list[StopCondition] | None = None,
                        history: list | None = None, **agent_options) -> Agent:
    """One support agent. The Agent keeps the conversation (agent.messages) across turns.

    history: a saved conversation (a previous agent.messages) to resume a support ticket, for
        example when the next customer message is handled by a new agent object. It is copied,
        so the new agent never changes the saved list.
    agent_options: extra Agent settings (the tests pass retry_strategy).
    """
    store = store or StoutStore()
    if stop_conditions is None:
        stop_conditions = default_stopping_conditions()
    return Agent(model=model, tools=make_store_tools(store), system_prompt=SYSTEM_PROMPT,
                 hooks=list(stop_conditions), callback_handler=None,
                 messages=copy.deepcopy(history) if history else None,
                 # Run a turn's tool calls one at a time, in order. The default executor runs
                 # them concurrently, so "failures in a row" (and the circuit breaker's single
                 # half-open trial call) would depend on which call happened to finish first.
                 tool_executor=SequentialToolExecutor(),
                 **agent_options)
```

The copy matters. The new agent appends to its `messages`. Without a copy it would change the
saved list in place, and the server's record of the ticket would no longer match what was
saved.

The other arguments set up the rest of the lab. The stopping conditions are passed as `hooks`.
Each one is an object that registers callbacks on the agent's lifecycle events.
`callback_handler=None` turns off streaming output to the console. `tool_executor` is explained
in section 06.

Run your starter demo, then the matching tests:

```powershell
python -m starter.support_agent
cd ..
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k "agent_calls_tool or state_persists or store_error or success_is_wrapped"
```

**Checkpoint 02.** Your starter demo prints the same six answer lines as the solution demo in
section 01 and ends with `Model calls: 4   Tokens used: 720`. The four tests pass.
`test_state_persists_across_turns` passes only after Task 02b: it resumes a saved ticket in a
new agent and checks that the model received the earlier conversation.

## 03 Iteration cap

### How a stop works

Every stopping condition in `stopping.py` ends a run through a field on a hook event. Three
fields are used in strands-agents 1.69.0:

- `BeforeModelCallEvent.cancel = "<text>"` skips the model call and ends the turn with
  `<text>` as the assistant's answer.
- `AfterToolsEvent.end_turn = "<text>"` ends the turn after the tools ran, without calling the
  model again.
- `BeforeToolCallEvent.cancel_tool = "<text>"` skips one tool call. The model sees `<text>` as
  an error result. Only the circuit breaker uses it.

In every case `agent(...)` returns normally. Nothing raises. The text comes from `_record_stop`.
It logs the reason and the detail, saves both in `agent.state`, and returns the text the
customer sees:

```python
def _record_stop(agent, reason: StopReason, detail: str) -> str:
    """Log the stop with its detail, save both in agent.state, and return the customer's text."""
    logger.warning("stop_reason=%s | %s", reason.value, detail)
    agent.state.set(STATE_KEY, reason.value)
    agent.state.set(DETAIL_KEY, detail)
    return STOP_MESSAGE
```

The customer always sees the same neutral message:

```python
STOP_MESSAGE = ("Sorry, I could not finish looking into this right now. "
                "A Stout Store teammate will follow up with you.")
```

The detail, such as "Used 1000 of 1000 tokens.", goes only to the log and to `agent.state`.
Budgets and limits are internal facts, and the customer has no use for them. The stop message
also becomes an assistant turn in `agent.messages`, so the model reads it on the customer's
next message. That is a second reason to keep internal numbers out of it.

The four reasons are distinct members of `StopReason`: `max_iterations`, `token_budget`,
`timeout`, and `circuit_open`. The caller reads the reason with `stop_reason(agent)`. It
returns `None` if the run finished on its own. You need `agent.state` for this, because a
hook-based stop ends with `AgentResult.stop_reason == "end_turn"`, the same value as a normal
answer.

### Task 03: `MaxIterations`

The simplest brake caps model responses per run. It needs two hooks. Count each completed
response after the call, and check the count before the next call. Fill in both halves of
`TODO (03)`:

```python
    def after_model_call(self, event: AfterModelCallEvent) -> None:
        if event.stop_response is None:          # failed (for example throttled): not a response
            return
        if stop_reason(event.agent):             # our own stop message, not a model response
            return
        self.responses += 1
```

```python
    def before_model_call(self, event: BeforeModelCallEvent) -> None:
        if event.cancel:                         # another condition already stopped the run
            return
        if self.responses >= self.max_calls:
            event.cancel = _record_stop(event.agent, StopReason.MAX_ITERATIONS,
                                        f"Reached {self.max_calls} model responses.")
```

**Why count responses, not calls.** Strands retries a failed model call inside the same loop
turn. The default `ModelRetryStrategy` retries a throttled call up to 6 attempts, with backoff
that starts at 4 seconds and grows to at most 240 seconds. Every attempt fires
`BeforeModelCallEvent` again. A cap counted in `before_model_call` would treat each retry as a
new call. During the Black Friday rush, when Bedrock throttles, `MaxIterations(6)` could stop
after one useful call and five throttled attempts. It would then log `max_iterations` for what
was really throttling. A failed attempt reaches `AfterModelCallEvent` with `stop_response` set
to `None`, so counting only real responses there ignores throttling retries. A malformed reply
that Strands retries (for example a `tool_use` stop with no tool call) is still counted, because
the model answered and you paid for it.

The second check in `after_model_call` handles a stop. When a condition cancels a call, the
stop message passes through `AfterModelCallEvent` in place of a model response. It is not one
of the model's answers, so it is not counted.

The check in `before_model_call` starts with `if event.cancel`. That check matters when several
conditions are registered, because they all handle the same `BeforeModelCallEvent`. Callbacks
for `BeforeModelCallEvent` run in registration order. The first condition to stop the run sets
`event.cancel`, and the rest leave it alone, so exactly one reason is logged. Callbacks for the
After* events (`AfterModelCallEvent`, `AfterToolCallEvent`, `AfterToolsEvent`) run in
**reverse** registration order. There, the condition registered last acts first.

Check your code from `labs/` with a runaway script of 50 identical stock checks and a cap of 3:

```powershell
python -c "from sim_model import ScriptedModel, loop_forever; from stout_store import StoutStore; from starter.support_agent import build_support_agent; from starter.stopping import MaxIterations; m = ScriptedModel(loop_forever('check_inventory', {'sku': 'CAP'}, 50)); a = build_support_agent(m, StoutStore(), [MaxIterations(3)]); print(a('Keep checking!')); print(a.state.get('stop_reason'), m.calls)"
```

Then, from the module folder:

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k max_iterations
```

**Checkpoint 03.** The log line reads `stop_reason=max_iterations | Reached 3 model
responses.`. The answer is the neutral stop message, and the last line is `max_iterations 3`.
The script still holds 47 unused turns. The agent stopped. It did not run out of script. Both
tests pass. In `test_max_iterations_ignores_model_retries`, the model is throttled once and
retried with zero delay. The run makes 3 attempts and gets 2 responses. A cap of 2 does not
stop it, and the customer gets the answer.

## 04 Token budget

An iteration cap limits calls, but calls are not equally expensive. Each model call resends the
conversation, so on a real model later calls use more input tokens than early ones. A token
budget limits the tokens a run uses.

Tokens are a proxy for cost, not dollars. On Amazon Bedrock, output tokens cost more than input
tokens. Cached input is priced separately and reported separately, as `cacheReadInputTokens`
and `cacheWriteInputTokens`. A budget on `totalTokens` caps usage, not spend. To cap spend,
weight each kind of token by the model's price on the Bedrock pricing page.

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

A stop message has no `metadata`, so the chained `.get(..., {})` calls add 0 for it.

Check it with a model that reports 500 tokens per call (400 in, 100 out) and a budget of 1,000:

```powershell
python -c "from sim_model import ScriptedModel, loop_forever; from stout_store import StoutStore; from starter.support_agent import build_support_agent; from starter.stopping import TokenBudget; m = ScriptedModel(loop_forever('check_inventory', {'sku': 'CAP'}, 50), input_tokens=400, output_tokens=100); a = build_support_agent(m, StoutStore(), [TokenBudget(1000)]); print(a('Keep checking!')); print(a.state.get('stop_reason'), m.calls)"
```

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k token_budget
```

**Checkpoint 04.** The log reads `Used 1000 of 1000 tokens.` and the last line is
`token_budget 2`. The test passes.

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
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k timeout
```

**Checkpoint 05.** The last line is `timeout 0`. The three timeout tests pass.

## 06 Circuit breaker

The first three conditions stop an agent that does too much. The circuit breaker protects the
store API when it fails. If the store is down, more calls will not help. Each failing call
costs a model call and adds load to an API that is already struggling.

### The pattern

A circuit breaker sits in front of a dependency, here the store API, and has three states:

- **Closed.** Normal operation. Calls go through, and the breaker counts availability failures
  in a row. When the count reaches `failure_threshold`, the breaker opens.
- **Open.** Calls are not made. The breaker fails fast: each store call is skipped and the run
  ends. After `cooldown_seconds`, the breaker lets the next call through as a trial.
- **Half-open.** The next call is a trial. If it succeeds, the breaker closes. If it fails, the breaker
  opens again and the cool-down restarts.

Three properties make this a circuit breaker and not a simple failure counter.

**State is shared across customer messages.** The breaker is not reset at the start of a run.
Its `reset()` does nothing. When the store goes down, the first ticket pays for
`failure_threshold` failed calls. Every ticket after it, until the cool-down ends, is answered
at once without calling the store. A counter that reset on every message would make every new
ticket pay for three failed calls again, which is the cost the pattern exists to prevent. To
share the state, give every agent that calls the store the same `CircuitBreaker` object.
`default_stopping_conditions()` creates a new breaker each time it is called. A server that
builds a new agent for each message (section 02) must therefore create one breaker at startup
and pass it in `stop_conditions` to every agent. This lab keeps the breaker's state in one
Python object, so it is shared within one process only. One breaker belongs to one dependency.
A second API would get its own breaker. Share only the breaker: create `MaxIterations`,
`TokenBudget`, and `Timeout` fresh for each agent, because their counters belong to one run.

This breaker is also single-threaded. `SequentialToolExecutor` orders the calls inside one
agent, but it does nothing across agents. If a server answers several messages at the same
time with one shared breaker, its state changes are not locked, and while one agent's half-open
trial is in flight, other agents' calls go through too. A production breaker locks its state
and admits one trial at a time; across processes it keeps its state in a shared store such as
DynamoDB, which a later module builds.

**Only availability failures count.** A `store_unavailable` error means the store failed. An
`unknown_order` or `unknown_product` error means the store answered and the request was wrong,
for example because the model invented a SKU. Input errors are the model's problem, not the
store's, and the other stopping conditions handle a model that keeps making them. The breaker
treats an input error like a success: the store answered, so the count resets.

```python
CLOSED, OPEN, HALF_OPEN = "closed", "open", "half_open"
AVAILABILITY_ERRORS = {"store_unavailable"}   # the store is down; not a bad order id or SKU


def is_availability_failure(result: dict) -> bool:
    """True if a tool result says the store itself failed (not that the request was wrong)."""
    if result.get("status") != "error":
        return False
    for block in result.get("content", []):
        if isinstance(block.get("json"), dict) and block["json"].get("error") in AVAILABILITY_ERRORS:
            return True
    return False
```

This helper depends on section 02: the tools return structured errors with a stable `error`
code, so the breaker can read it.

**Tool calls run one at a time.** By default Strands runs the tool calls of one model turn
concurrently. "Failures in a row" would then depend on which call finished first, and a
half-open breaker could let several trial calls through at once. `build_support_agent` passes
`tool_executor=SequentialToolExecutor()`, so a turn's tool calls run in order and the count is
deterministic.

The `StoreOutage` wrapper in `labs/store_outage.py` simulates the outage. `StoreOutage(StoutStore(),
down=True)` makes every store call fail with `store_unavailable`, and `store.calls` counts the
calls that reached the store.

### Task 06: `CircuitBreaker`

The breaker uses three events. `BeforeToolCallEvent` fires before each tool call and can skip
it. `AfterToolCallEvent` fires after each tool call and carries the result. `AfterToolsEvent`
fires once after all the tools in a model turn have run. The helpers `_open()` and
`_cooldown_over()` are provided. Fill in the three parts of `TODO (06)`.

Before each store call, fail fast while the breaker is open, or let one trial call through
once the cool-down is over:

```python
    def before_tool_call(self, event: BeforeToolCallEvent) -> None:
        if self.state == OPEN and self._cooldown_over():
            self.state = HALF_OPEN                       # let this one call through as a trial
            logger.info("circuit=half_open: trying the store again")
        elif self.state == OPEN:
            event.cancel_tool = "store_unavailable: skipped, the store API is failing (circuit open)."
```

After each store call, count availability failures, and close the breaker when the store
answers:

```python
    def after_tool_call(self, event: AfterToolCallEvent) -> None:
        if event.cancel_message is not None:             # skipped by the open breaker: no store call
            return
        if is_availability_failure(event.result):
            self.failures += 1
            logger.info("tool=%s store unavailable (%d in a row)", event.tool_use["name"], self.failures)
            if self.state == HALF_OPEN or self.failures >= self.failure_threshold:
                self._open()
        else:                                            # success or input error: the store answered
            if self.state == HALF_OPEN:
                logger.info("circuit=closed: the store answered")
            self.state, self.failures = CLOSED, 0
```

After the turn's tools, end the run while the breaker is open:

```python
    def after_tools(self, event: AfterToolsEvent) -> None:
        if not event.end_turn and self.state == OPEN:
            event.end_turn = _record_stop(
                event.agent, StopReason.CIRCUIT_OPEN,
                f"Store API unavailable: {self.failures} failures in a row; "
                f"retry after a {self.cooldown_seconds:.0f}s cool-down.")
```

The breaker stops the run with `end_turn`, not `cancel`. It acts right after the third failing
tool call, so the model is never called a fourth time in that run. A skipped call still
reaches `AfterToolCallEvent`, with `event.cancel_message` set. That call never reached the
store, so it is not counted.

Check it from `labs/` with the store down. The first message opens the breaker. The second
message comes well inside the 30-second cool-down:

```powershell
python -c "from sim_model import ScriptedModel, loop_forever; from stout_store import StoutStore; from store_outage import StoreOutage; from starter.support_agent import build_support_agent; from starter.stopping import CircuitBreaker; s = StoreOutage(StoutStore(), down=True); b = CircuitBreaker(3); m = ScriptedModel(loop_forever('get_order', {'order_id': '1042'}, 50)); a = build_support_agent(m, s, [b]); print(a('Where is order 1042?')); print(a.state.get('stop_reason'), m.calls, s.calls, b.state); print(a('Any update on order 1042?')); print(a.state.get('stop_reason'), m.calls, s.calls, b.state)"
```

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k breaker
```

**Checkpoint 06.** The first status line is `circuit_open 3 3 open`: three model calls, three
store calls, and the breaker is open. The second status line is `circuit_open 4 3 open`. The
second message used one model call, the model's request for `get_order`. The breaker skipped
that call, so the store was not called again. The six breaker tests pass:

- `opens_after_failures`: three `store_unavailable` results open the breaker.
- `open_breaker_fails_fast_on_next_message`: within the cool-down, the next message makes no
  store call.
- `half_open_recovers`: after the cool-down, one trial call succeeds and the breaker closes.
- `half_open_failure_reopens`: the trial call fails, and the breaker opens again with a new
  cool-down.
- `ignores_input_errors`: five `unknown_order` results leave the breaker closed.
- `resets_on_success`: store calls 1, 2, 4, and 5 fail and call 3 succeeds. The count never
  reaches 3, and the run finishes normally.

### All four together

The agent's defaults combine all four conditions:

```python
def default_stopping_conditions() -> list[StopCondition]:
    """Sensible limits for one support question during the Black Friday rush."""
    return [MaxIterations(6), TokenBudget(2000), Timeout(30.0), CircuitBreaker(3)]
```

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k "stop_reasons_are_distinct or default_conditions"
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q
```

**Checkpoint 06b.** A runaway stock check under the defaults stops with `max_iterations` after
6 calls. At 180 tokens per call, 6 calls use 1,080 tokens, which is well under the 2,000-token
budget. The full test suite passes against your starter. The CI-only starter checks and the
live smoke test show as skipped.

### The built-in limits in Strands 1.69.0

Strands 1.69.0 ships per-invocation limits and cancellation. You do not have to write hooks for
turns, tokens, or a deadline.

`limits=` caps loop turns and tokens for one call to the agent:

```python
def ask_with_limits(agent, prompt: str, turns: int = 6, total_tokens: int = 2000) -> AgentResult:
    """Built-in per-invocation limits instead of MaxIterations and TokenBudget."""
    return agent(prompt, limits={"turns": turns, "total_tokens": total_tokens})
```

The run stops at the next turn boundary, and no exception is raised. `result.stop_reason` is
`"limit_turns"`, `"limit_total_tokens"`, or `"limit_output_tokens"`. The token limits are soft,
like `TokenBudget`: a run can overshoot by one response.

`cancel_signal=` takes a `threading.Event` that the caller owns. Setting the event cancels the
run. A timer gives you a deadline:

```python
def ask_with_deadline(agent, prompt: str, seconds: float,
                      cancel_signal: threading.Event | None = None) -> AgentResult:
    """Built-in cancellation instead of Timeout: a timer sets a caller-owned event."""
    signal = cancel_signal or threading.Event()
    timer = threading.Timer(seconds, signal.set)
    timer.daemon = True
    timer.start()
    try:
        return agent(prompt, cancel_signal=signal)
    finally:
        timer.cancel()
```

A cancelled run reports `result.stop_reason == "cancelled"`. `agent.cancel()` does the same
from the agent's side and is thread-safe. On an idle agent it cancels the next invocation.
Cancellation is cooperative: Strands checks the signal while the model streams and before tools
run, so a hung tool is not interrupted. An event stays set, so use a fresh event for each call,
or clear it before you reuse it.

Run the comparison demo from `labs/`:

```powershell
python -m solution.builtin_limits
```

```text
limits={'turns': 3}   stop_reason=limit_turns   model calls=3
cancel_signal set    stop_reason=cancelled
agent.cancel()       stop_reason=cancelled
```

Each built-in reports its own `stop_reason` on the result. The hook-based stops you wrote
report `"end_turn"`, the same as a normal answer, and need `agent.state` to say why.

This lab builds the limits as hooks for two reasons. Writing them teaches the hook lifecycle:
which event fires when, what each field does, and how retries and callback order affect a
stop. Hooks are also how you add policy that Strands does not ship, such as the circuit breaker.
In production code, prefer the built-ins for turns, tokens, and deadlines, and add hooks only
for custom policy such as the breaker.

## 07 Design limits

Each of these limits shapes what the brakes can and cannot promise the store manager.

**Limits reset per run.** Every condition clears the stop reason on `BeforeInvocationEvent`,
which fires at the start of each `agent(...)` call, and then calls its own `reset()`:

```python
    def _start_run(self, event: BeforeInvocationEvent) -> None:
        event.agent.state.set(STATE_KEY, None)
        event.agent.state.set(DETAIL_KEY, None)
        self.reset()
```

A "run" is one customer message. `MaxIterations`, `TokenBudget`, and `Timeout` start fresh
each time. The circuit breaker is the exception: its `reset()` does nothing, because its state
describes the store, not the message. The conversation keeps growing across runs (section 02)
until the agent's conversation manager trims it. By default Strands uses a sliding-window
conversation manager that drops the oldest messages. A customer who sends "any news?" twenty
times still gets twenty full budgets. `agent.event_loop_metrics.accumulated_usage` keeps
adding across runs, and `TokenBudget.used` does not. A cap per conversation or per customer
needs its own counter, one that does not reset.

**Retries count as calls unless you count responses.** Strands retries a throttled model call
inside the same turn, and `BeforeModelCallEvent` fires on every attempt. That is why
`MaxIterations` counts responses in `AfterModelCallEvent` (section 03). `TokenBudget` is safe
for the same reason: a failed attempt has no `stop_response` and reports no usage. `Timeout`
does see the retries. Backoff waits are wall-clock time, so a run that spends 30 seconds in
backoff stops with `timeout`. For a waiting customer that is the right outcome, but the log
says `timeout` when the cause was throttling. Check the model's error logs before raising the
limit.

**The token budget can overshoot by one model call.** The budget is checked before a call, but
the tokens that call uses are known only after it returns. Suppose a budget is 5,000 tokens.
If 4,600 tokens are used, the next call is allowed. If that call uses 1,300 tokens, the run
ends at 5,900. Section 04 showed the same effect at small scale: 1,080 of 1,000. Part of the
overshoot can be checked in advance. `BeforeModelCallEvent.projected_input_tokens` estimates
the next call's input before it is sent, and the model's `max_tokens` setting bounds its
output. A condition that compares `used + projected_input_tokens + max_tokens` with the budget
can refuse a call that would overshoot. Without that check, set the budget below the real
ceiling by at least the size of your largest expected call.

**The timeout is checked before model calls.** `Timeout` never interrupts work in progress. A
slow model response or a hung tool call runs to completion, and the timeout trips only at the
next model call. A run can exceed its limit by one model call plus the tools that follow it. A
hard limit on a single store API call belongs in the tool itself, which module 3 adds.

### In-process hooks and service-level guards

Every brake in this lab runs inside the agent's Python process. It works only if that code is
correct and the process keeps running. AWS also offers guards outside the process.

- **Step Functions.** A Step Functions state machine can set `TimeoutSeconds`, for the whole
  execution or for one task, so work that runs too long fails. The `Retry` and `Catch` fields
  on a state retry an error with backoff or route it to a fallback state.
- **Lambda.** A Lambda function's timeout ends the invocation, whatever the code is doing.
- **IAM.** An IAM policy that allows `bedrock:InvokeModel*` only on specific model or
  inference-profile ARNs bounds which models the agent can call at all.

These service-level guards hold even when the agent code is wrong or hung. That is something a
hook cannot promise. They are also coarse. None of them sees a token count, and none can tell
`store_unavailable` from `unknown_order`. Use both layers: service-level guards as the outer
bound, and hooks or the built-in limits for policy inside a run.

> **On the exam (AIP-C01).** The exam guide places agents in Content Domain 2, which is 26% of
> the exam.
>
> - **Sections 03 to 06** (iteration cap, token budget, timeout, circuit breaker): Skill 2.1.3,
>   safeguarded AI workflows. The skill names stopping conditions, timeout mechanisms, IAM
>   policies to enforce resource boundaries, and circuit breakers to mitigate failures. The
>   exam frames these controls with AWS services: Step Functions for stopping conditions,
>   Lambda timeouts, and IAM boundaries. The previous subsection covers that side.
> - **Sections 02 and 07** (a Strands agent, conversation state, limits that reset per run):
>   Skill 2.1.1, Strands Agents and state management.
> - **Sections 03 to 06 written as hooks, and section 02's structured tool errors:** Skill
>   2.1.6, custom behaviors through the Strands API, and error handling.
> - **Section 07, "Retries count as calls unless you count responses":** Skill 2.4.3,
>   exponential backoff, and the neutral stop message as graceful degradation.
> - **Sections 04 and 07, token budgets and retries:** Skill 2.5.1, token limit management and
>   retry strategies for model timeouts.

## 08 Quiz: runaway and failing transcripts

Answer in `quiz-runaway.md`. Show your arithmetic. Assume the default limits from section 06:
`MaxIterations(6)`, `TokenBudget(2000)`, `Timeout(30.0)`, `CircuitBreaker(3)` with its default
30-second cool-down, registered in that order. These transcripts come from a real model, so
token counts vary per call. No model call in them was throttled or retried.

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

**Transcript B.** Same agent, a different customer. The run uses 1,500 tokens through model
call 6 and takes 12 seconds.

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

6. Give the circuit breaker's failure count after each tool result. Does the breaker open?
   Explain using the error codes.
7. Which condition ends this run, and in place of which step? Write the log line it produces.
8. What text does the customer see at the end of this run? Where does an operator find the
   reason and the detail? What does the model see of this stop when the customer writes again?
9. The `unknown_product` message does not list the valid SKUs. Propose one change to the tool's
   error result that would have helped the model recover by step 3.

**Transcript C.** At 14:02 on Black Friday the store API stops responding. It recovers at
14:02:40. Three tickets arrive, handled by agents that share one `CircuitBreaker(3)` object.
Every store call made during the outage returns `store_unavailable`.

```text
time      ticket  event
14:02:00  #6101   model call 1 -> toolUse get_order {"order_id": "1042"}
14:02:01  #6101   toolResult error {"error": "store_unavailable", "message": "The store API is not responding. Try again later."}
14:02:02  #6101   model call 2 -> toolUse get_order {"order_id": "1042"}
14:02:03  #6101   toolResult error {"error": "store_unavailable", ...}
14:02:04  #6101   model call 3 -> toolUse get_order {"order_id": "1042"}
14:02:05  #6101   toolResult error {"error": "store_unavailable", ...}
14:02:20  #6102   model call 1 -> toolUse check_inventory {"sku": "CAP"}
14:02:50  #6103   model call 1 -> toolUse get_order {"order_id": "1044"}
```

10. What does the breaker do after the tool result at 14:02:05? How many model calls and store
    calls did ticket #6101 make in total?
11. At 14:02:20, what state is the breaker in? Is the store called? What tool result does the
    model see, and how does the run for #6102 end?
12. At 14:02:50, what state is the breaker in, and what happens to the `get_order` call? Give the
    breaker's state after that call. What would its state be if the store were still down?
13. During a 10-minute outage, 100 tickets arrive evenly spaced, and each asks about one order.
    Estimate how many store calls are made with the shared breaker, and how many with a
    counter that resets at the start of every customer message. State your assumptions.

**Transcript D.** A customer sends "Any news on the cap?" once a minute for 15 minutes. Each run
makes 2 model calls (one `check_inventory`, one answer). The first run uses about 600 tokens.

14. Does any stopping condition trip? Do the later runs use more or fewer tokens than the first,
    and why? Estimate the total for the conversation, and say how the default conversation
    manager limits the growth. Name the design limit involved and describe the counter you
    would add to cap the conversation's total.

## 09 Cleanup

There is nothing in AWS to delete. This lab creates no AWS resources. The store and the model
live in memory and disappear when each Python process exits. To reset your environment, close
the terminal or run `deactivate` to leave the virtual environment. Keep `.venv`, because module 3
uses it.

### Optional live check on Amazon Bedrock

The test file has an optional, ungraded live smoke test, `test_live_bedrock_smoke`. It is off by
default. It sends one question to a real model on Amazon Bedrock and creates no AWS resources.
If you choose to run it:

- **Region.** The test uses `us-east-1` unless you set `CNIT300_BEDROCK_REGION`.
- **Model.** Use an inference-profile ID. Many current models must be called through an
  inference profile, the ID with the `us.` prefix, not through the base model ID. The test
  suggests the low-cost profile `us.amazon.nova-micro-v1:0`. Serverless models such as Nova
  Micro are enabled by default; Anthropic models need a one-time use-case form the first time.
  Your IAM policy (below) controls access.
- **Permissions.** The agent streams its responses, so your role needs one action:
  `bedrock:InvokeModelWithResponseStream`. Scope it to the inference-profile ARN and the
  foundation-model ARNs it routes to, for example
  `arn:aws:bedrock:us-east-1:<account-id>:inference-profile/us.amazon.nova-micro-v1:0` and
  `arn:aws:bedrock:*::foundation-model/amazon.nova-micro-v1:0`.
- **Sign-in.** Sign in with your own AWS login, `aws login` or IAM Identity Center
  (`aws sso login`). Do not create access keys, and never put credentials in a file in this
  repository.
- **Worst-case cost.** The binding limit is `MaxIterations(3)`: at most 3 model calls. Each
  sends the system prompt, two tool specs, and a short history (well under 2,000 tokens) and
  returns at most 256 tokens, so the run uses under 7,000 tokens. `TokenBudget(4000)` is a
  second guard. Model retries are off, so throttling fails the test instead of
  retrying. The worst-case cost is that token count times the model's per-token price. Check
  the current price for your model at https://aws.amazon.com/bedrock/pricing/.

```powershell
aws login
$env:CNIT300_LIVE = "1"
$env:CNIT300_BEDROCK_MODEL_ID = "us.amazon.nova-micro-v1:0"
$env:CNIT300_BEDROCK_REGION = "us-east-1"
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k live_bedrock
```

The live check creates nothing in AWS, so there is still nothing to clean up there. Clear the
variables afterward:

```powershell
Remove-Item Env:CNIT300_LIVE, Env:CNIT300_BEDROCK_MODEL_ID, Env:CNIT300_BEDROCK_REGION, Env:CNIT300_IMPL -ErrorAction SilentlyContinue
```

## 10 Troubleshooting

| Symptom | Check |
|---|---|
| Tests pass before you wrote any code | `CNIT300_IMPL` is not set, so the tests ran the solution. Start the command with `$env:CNIT300_IMPL = "starter";`. |
| `ValueError: CNIT300_IMPL must be 'solution' or 'starter'` | The variable has a typo. Set it to exactly `starter`. |
| `ModuleNotFoundError: No module named 'sim_model'`, `'store_outage'`, or `'starter'` | Run lab commands from `labs/`, and tests from the module folder. |
| `ModuleNotFoundError: No module named 'strands'` | Activate `.venv` and run `pip install -r requirements.txt` from the repository root. |
| `ScriptExhausted: script has no turn 51` | No condition stopped the run. The TODO body is still `pass`, or it never sets `event.cancel` or `event.end_turn`. |
| `ScriptExhausted` in your demo | Section 02: you added a question to `questions` but not its two scripted turns. |
| `the resumed agent did not get the saved conversation` | Task 02b: pass `history` to `Agent` as `messages`. |
| `resuming must copy the history, not change the saved list` | Pass `copy.deepcopy(history)`, not `history` itself. |
| `test_agent_calls_tool` fails on the stock result | `check_inventory` returns the raw store record. Return `_store_result(...)`, as `get_order` does. |
| The run stops but `stop_reason` prints `None` | You set `event.cancel` to your own string instead of the return value of `_record_stop`. |
| Two `stop_reason=` warnings for one run | A condition does not check `event.cancel` (or `event.end_turn`) before stopping. |
| `MaxIterations(3)` stops after 2 or 4 calls | Compare with `>=`. Count in `after_model_call`, not in `before_model_call`. |
| `test_max_iterations_ignores_model_retries` fails | You count attempts. Count only when `event.stop_response` is not `None`. |
| `TokenBudget` never trips | `after_model_call` does not add `totalTokens` to `self.used`, or it reads the wrong key. |
| The breaker opens on bad order ids or SKUs | You counted every `status == "error"`. Count only `is_availability_failure(event.result)`. |
| The circuit breaker never opens | `after_tool_call` never increments `self.failures` or never calls `self._open()`, or `after_tools` tests something other than `self.state == OPEN`. |
| The breaker opens despite a success in between | The `else` branch of `after_tool_call` must set `self.state, self.failures = CLOSED, 0`. |
| The second message still calls the store while the breaker is open | `before_tool_call` does not set `event.cancel_tool` when the state is `OPEN`. |
| The breaker stays open after the cool-down | `before_tool_call` must move to `HALF_OPEN` when `self._cooldown_over()` is true. |
| A skipped call counts as a failure | `after_tool_call` must return early when `event.cancel_message is not None`. |
| The model never offers `check_inventory` | It is missing from the list `make_store_tools` returns. |

## 11 Official references

Check the version: this lab pins strands-agents 1.69.0. The docs track the latest release, so
names can differ from what you see here. When they differ, the pinned package's source is
authoritative. The hook events used here, including `BeforeModelCallEvent.cancel` and
`AfterToolsEvent.end_turn`, are defined in `strands/hooks/events.py`. The built-in limits are
defined in `strands/types/agent.py` (`Limits`) and documented on `Agent.__call__` in
`strands/agent/agent.py`.

- Agent loop, invocation limits, and cancellation: https://strandsagents.com/docs/user-guide/sdk/agents/agent-loop/
- Agent state: https://strandsagents.com/docs/user-guide/sdk/agents/state/
- Custom tools: https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/
- Hooks: https://strandsagents.com/docs/user-guide/sdk/agents/hooks/
- Circuit breaker pattern (AWS Prescriptive Guidance): https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/circuit-breaker.html
- Amazon Bedrock pricing: https://aws.amazon.com/bedrock/pricing/
- Amazon Bedrock IAM actions: https://docs.aws.amazon.com/service-authorization/latest/reference/list_amazonbedrock.html
- Amazon Bedrock inference profiles: https://docs.aws.amazon.com/bedrock/latest/userguide/inference-profiles-support.html
- AIP-C01 exam guide: https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01.html
- AIP-C01 Content Domain 2: https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01-domain2.html

## 12 Submission

Submit:

- `labs/starter/support_agent.py` with both parts of `TODO (02)` done.
- `labs/starter/stopping.py` with `TODO (03)` through `TODO (06)` done.
- `checkpoints.txt`: the output of your starter demo (section 02), of the checkpoint commands
  in sections 03 to 06, and of the full test suite run with `$env:CNIT300_IMPL = "starter"`.
- `quiz-runaway.md`: your answers to the section 08 quiz.

When in doubt, go Stout!
