# Module 3: Stout Store's Tools as a Reliable MCP Server

The support agent from module 2 answers "Where is my order?" and knows when to stop. Two
requests have reached your desk since. The operations team wants an agent of its own later in
the term, and it needs the same order lookups. Your manager also wants the support agent to
handle returns and refunds. She is blunt about the risk: "A wrong refund is real money out of
the store. I want the tools to refuse a bad refund, no matter which agent asks or what the
model says." Then, during the Cyber Monday sale, the store API slows to a crawl, and the
agent has to cope with that too.

In this lab you move the store's tools out of the agent and into a tool server that any agent
can use, and you make those tools hard to misuse.

**Cost: $0.** The lab runs fully offline, on the simulated Stout Store and the simulated model.
The MCP server runs on your machine as a child process. You do not need an AWS account, nothing
is deployed, and nothing is billed. Plan on about four hours.

## 00 What you will build

You will build a local MCP server that exposes four store tools, `get_order`,
`check_inventory`, `start_return`, and `issue_refund`, with typed and validated parameters,
structured errors, and a per-call timeout. You will connect the module 2 support agent to it as
an MCP client, inject store faults, and record how the agent behaves.

| Component | File | Role |
|---|---|---|
| Simulated Stout Store | `labs/stout_store.py` | In-memory store with seed data. It enforces the business rules, including the refund cap. |
| Simulated model | `labs/sim_model.py` | `ScriptedModel` replays scripted model turns, as in module 2. |
| Store MCP server | `labs/starter/store_server.py` | Serves the four tools over MCP. You add three tools (TODO 01), error actions (TODO 02), and the timeout (TODO 03). |
| MCP client | `labs/starter/store_client.py` | Starts the server and connects to it with the Strands `MCPClient`. You fill TODO 04a. |
| Support agent | `labs/starter/support_agent.py` | Module 2's agent. You let it take MCP tools (TODO 04b, 04c). |
| Stopping conditions | `labs/starter/stopping.py` | Module 2's finished hooks, including the `CircuitBreaker`. No changes. |
| Fault injection | `labs/starter/faults.py` | `FaultyStore` makes the store time out, fail, or send broken data. You fill TODO 05. |
| Reference solution | `labs/solution/` | The finished lab. It is checkpoint 03, where module 4 starts. |
| Lab tests | `tests/test_lab.py` | Offline pytest checks. Every MCP test starts the real server and performs a real handshake. |

**Starting checkpoint (checkpoint 02):** the module 2 support agent with its four stopping
conditions. `support_agent.py` and `stopping.py` in `labs/starter` are module 2's solution,
unchanged. Each `TODO` names the section of this handout that covers it.

Use the virtual environment from module 2. The requirements file pins
`strands-agents==1.69.0` and `mcp==2.3.0`. If you are starting fresh, from the repository root:

```powershell
py -3.12 -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Run lab code from `modules/cnit300-m03-mcp-tools/labs`. Run tests from
`modules/cnit300-m03-mcp-tools`. As in module 2, `CNIT300_IMPL = "starter"` makes the tests
run your code, and every checkpoint command sets it first. The CI-only starter checks and the
live Bedrock test show as skipped in your runs.

## 01 MCP, the handshake, and typed tools

### What MCP is, and why a tool server

In module 2 the tools were Python functions inside the agent's process. Only that agent could
call them, and each new agent would need its own copy. Copies drift: one agent's
`issue_refund` gets the cap fixed, another's does not.

The Model Context Protocol (MCP) is an open protocol for this boundary. An **MCP server**
publishes tools, each with a name, a description, and a JSON Schema for its input. An **MCP
client**, inside an agent, discovers those tools and calls them. Client and server exchange
JSON-RPC messages over a transport. This lab uses stdio: the client starts the server as a
child process and talks to it over the child's stdin and stdout.

For Stout Store this gives one contract for many agents. The support agent today and the
operations agent later call the same `issue_refund`, with the same schema and the same cap. The
rules live in one place, next to the store, and no agent can skip them by passing different
arguments. A tool server must therefore assume every caller is careless: the model may invent
an order id, send a price as text, or ask for a refund ten times too large.

### The pinned protocol version

MCP revisions are named by date. The installed `mcp` 2.3.0 SDK serves two revisions on one
connection: 2025-11-25, where a client opens with an `initialize` request, and the stateless
2026-07-28 revision, where a client opens with `server/discover`. The Strands 1.69.0
`MCPClient` negotiates 2026-07-28, and AgentCore Runtime announced support for MCP protocol
version 2026-07-28 in November 2026. The server pins that one version:

```python
PROTOCOL_VERSION = "2026-07-28"
assert PROTOCOL_VERSION in MODERN_PROTOCOL_VERSIONS, "the installed mcp SDK no longer speaks the pinned version"
```

The `assert` fails at start-up if a future SDK upgrade drops the pinned revision, so you find
out before a student or an agent does. A small server middleware refuses tool requests from a
client that negotiated any other version, with an error that names both:

```python
async def pin_protocol_version(ctx, call_next):
    """Serve tools only to clients that negotiated PROTOCOL_VERSION."""
    if ctx.method.startswith("tools/") and ctx.protocol_version != PROTOCOL_VERSION:
        raise MCPError(code=UNSUPPORTED_PROTOCOL_VERSION,
                       message=f"This server is pinned to MCP {PROTOCOL_VERSION}; "
                               f"the client negotiated {ctx.protocol_version}.",
                       data={"supported": [PROTOCOL_VERSION]})
    return await call_next(ctx)
```

Pinning trades flexibility for predictability. A client on an older revision gets a clear
refusal instead of subtle differences in behavior. The cost is that you must move the pin on
purpose when the protocol moves.

### Trace the handshake

Run a bare MCP client against the finished server from `labs/`. It uses the `mcp` SDK
directly, the same way the tests do:

```powershell
cd modules\cnit300-m03-mcp-tools\labs
$trace = @'
import anyio, json, sys
from mcp import ClientSession, StdioServerParameters, stdio_client

async def main(module):
    params = StdioServerParameters(command=sys.executable, args=["-m", module])
    async with stdio_client(params) as (read, write, *_):
        async with ClientSession(read, write) as session:
            await session.discover()
            print("protocol:", session.protocol_version)
            tools = (await session.list_tools()).tools
            for t in tools:
                print(t.name, list(t.input_schema["properties"]))
            print(json.dumps(tools[-1].input_schema["properties"], indent=1))

anyio.run(main, sys.argv[1])
'@
$trace | python - solution.store_server
```

Expected output (the schema is trimmed; pydantic also adds a `title` to each field):

```text
protocol: 2026-07-28
get_order ['order_id']
check_inventory ['sku']
start_return ['order_id', 'sku', 'reason']
issue_refund ['return_id', 'amount_cents']
{"return_id":    {"description": "The id start_return gave, like RET001.",
                  "pattern": "^RET[0-9]{3}$", "type": "string"},
 "amount_cents": {"description": "Whole cents, like 1400 for $14.00.",
                  "exclusiveMinimum": 0, "type": "integer"}}
```

Read it as the protocol:

1. **Start.** `stdio_client` starts `python -m solution.store_server` as a child process.
2. **Discover.** `session.discover()` sends `server/discover`. The two sides agree on
   2026-07-28.
3. **List.** `list_tools()` sends `tools/list`. The server answers with each tool's name,
   description, and input schema. This is everything a model will know about the tools.
4. **Call.** Later, `tools/call` sends a tool name and arguments and gets a result back.
5. **Close.** Leaving the `async with` closes the session and stops the child process.

### Typed parameters

The server is built with `MCPServer` from `mcp` 2.3.0. A tool is an async function decorated
with `@server.tool()`. The SDK builds the input schema from the type hints, and the model reads
the docstring. Before the function runs, the SDK validates the arguments against the same
signature. The schema is a promise and a check at the same time.

The parameter types carry the rules:

```python
OrderId = Annotated[str, Field(pattern=r"^#?[0-9]{4}$",
                               description="The 4-digit order id, like 1042 (a leading # is fine).")]
Sku = Literal["TSHIRT", "MUG", "NOTEBOOK", "CAP", "USB", "HEADPHONES"]
ReturnId = Annotated[str, Field(pattern=r"^RET[0-9]{3}$", description="The id start_return gave, like RET001.")]
Cents = Annotated[int, Field(gt=0, strict=True, description="Whole cents, like 1400 for $14.00.")]
Reason = Annotated[str, Field(min_length=1, max_length=200, description="Why the customer is returning it.")]
```

- `OrderId` is a pattern, so `"42"` and `"1042; DROP TABLE"` never reach the store.
- `Sku` is a `Literal`, which becomes an `enum` in the schema. The model sees the six valid
  values before its first call. The enum is exact: `"cap"` is refused, even though the store
  itself would accept it.
- `Cents` is a strict, positive `int`. Without `strict=True`, pydantic would coerce the text
  `"1400"` to 1400. Money should never be guessed from text. Strictness does not appear in the
  schema, so the server enforces more than it advertises.
- `Reason` is bounded, so a customer's essay cannot be stored as a reason.

### Task 01: three more tools

Fill both parts of `TODO 01` in `labs/starter/store_server.py`. Define the four remaining types
as shown above, then add three tools after `get_order`:

```python
    @server.tool()
    async def check_inventory(sku: Sku) -> CallToolResult:
        """Check whether a product is in stock, and its restock date if it is sold out."""
        return await call_store(store.check_inventory, sku)

    @server.tool()
    async def start_return(order_id: OrderId, sku: Sku, reason: Reason) -> CallToolResult:
        """Open a return for one item of a delivered order. Gives a return_id and the refund due in cents."""
        return await call_store(store.start_return, order_id, sku, reason)

    @server.tool()
    async def issue_refund(return_id: ReturnId, amount_cents: Cents) -> CallToolResult:
        """Refund a return. amount_cents can never exceed the refund due that start_return reported."""
        return await call_store(store.issue_refund, return_id, amount_cents)
```

Each tool is one line that hands the call to `call_store`, which section 03 finishes. Run the
trace against your server, then the tests, from the module folder:

```powershell
$trace | python - starter.store_server
cd ..
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k "server_lists_tools or pinned"
```

**Checkpoint 01.** Your trace prints the same output as the solution's. Both tests pass:
`test_server_lists_tools` checks the version, the four names, the descriptions, and each
schema; `test_server_is_pinned_to_one_protocol_version` makes an `initialize` handshake and
checks that the server refuses it with a message naming 2026-07-28 and 2025-11-25.

## 02 Validation and structured errors

### The refund cap

The cap is enforced in two layers. The schema rejects a refund that is zero, negative,
fractional, or text. The store rejects a refund larger than the `refund_due_cents` that
`start_return` recorded, which is the price of the returned item and so never more than the
order total. Order 1041 is one Stout T-Shirt at 2,200 cents. A request for 2,201 cents comes
back as `amount_exceeds_due` with the message "Refund 2201 exceeds the 2200 cents due for this
return." The store also refuses a second refund of the same return (`already_refunded`) and any
refund over 5,000 cents without a manager (`needs_approval`, module 9).

Neither layer trusts the model. A prompt that persuades the model to refund $999 changes the
arguments, not the rules.

One limit remains. The cap is per return, and the simulated store does not check whether an
item already has an open return. Two returns for the same T-Shirt would each be due 2,200
cents. Keep this in mind for the quiz in section 08.

### Why the agent needs an action

An error that says only "something went wrong" leaves the model to guess, and a model that
guesses either gives up too early or retries forever. Each error from this server tells the
agent what to do next, with one of three actions:

- `retry`: the store failed or was too slow. The same call may work later.
- `fix_arguments`: the request was wrong. Change the arguments, or ask the customer.
- `stop`: no change of arguments will help. Do not call again. Explain, and hand off.

```python
ACTIONS = {
    "store_unavailable": "retry",            # the store failed or was too slow; it may work next time
    "invalid_arguments": "fix_arguments",    # the call did not match the tool's schema
    "unknown_order": "fix_arguments",
    "unknown_product": "fix_arguments",
    "unknown_return": "fix_arguments",
    "item_not_in_order": "fix_arguments",
    "invalid_amount": "fix_arguments",
    "amount_exceeds_due": "fix_arguments",   # the refund cap: ask for no more than is due
}   # anything else (final_sale, needs_approval, bad_store_data, ...) is "stop": do not call again
```

Unknown codes default to `stop`. A new store error the table does not know about should halt
the agent, not invite retries.

The action also serves code, not only the model. Module 2's circuit breaker reads the `error`
code to tell an outage from a bad request. Module 9's approval step will route `needs_approval`
to a manager.

### Task 02: give every error an action

Fill the three parts of `TODO 02`. First fill `ACTIONS` as above. Then add the action to every
error result:

```python
def error_result(code: str, message: str) -> CallToolResult:
    """A structured error the agent can act on, marked is_error."""
    body = {"error": code, "message": message, "action": ACTIONS.get(code, "stop")}
    return CallToolResult(content=[TextContent(type="text", text=json.dumps(body))],
                          structured_content=body, is_error=True)
```

The result carries the body twice: as JSON text, which every client can read, and as
structured content. `is_error=True` marks it as an error at the protocol level.

Last, argument errors. When the SDK's validation fails, it raises `ToolError` from a pydantic
`ValidationError`, and by default the client receives plain text. Override `call_tool`, the
entry point for every tool call, so these errors look like all the others:

```python
    async def call_tool(self, name: str, arguments: dict[str, Any], context=None):
        try:
            return await super().call_tool(name, arguments, context)
        except ToolError as exc:
            if isinstance(exc.__cause__, ValidationError):
                return error_result("invalid_arguments", describe(exc.__cause__))
            raise
```

`describe` names each bad field and the rule it broke, for example `amount_cents: Input should
be greater than 0`. It leaves out the rejected values, because they are the caller's data and
can contain customer text.

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k "rejects_invalid or refund_capped or structured_error"
```

**Checkpoint 02.** The three tests pass. `rejects_invalid_arguments` sends eleven bad calls and
expects `invalid_arguments` with `fix_arguments` and the field named. `refund_capped_at_order_total`
returns the T-Shirt, is refused at 2,201 and 99,999,999 cents, refunds 2,200, and is refused a
second time with `already_refunded` and `stop`. `returns_structured_error` checks
`unknown_order`, `final_sale`, `not_delivered`, and `unknown_return`, each with its action.

## 03 Per-call timeouts

Module 2's `Timeout` is checked before model calls, so a hung store call runs until it
finishes, however long that is. Section 07 of module 2 said that a hard limit on one store call
belongs in the tool. This is that limit.

### Task 03: bound every store call

The store client blocks, so it cannot be cancelled in the middle of a call. Fill `TODO 03` in
`call_store`: run the call in a worker thread under an `anyio` deadline, and abandon the thread
if the deadline passes:

```python
    async def call_store(method, *args, record: type[BaseModel] | None = None) -> CallToolResult:
        try:
            with anyio.fail_after(timeout):
                # The store client blocks, so it runs in a worker thread. If the deadline passes,
                # the thread is abandoned and the agent gets an answer now.
                data = await anyio.to_thread.run_sync(functools.partial(method, *args),
                                                      abandon_on_cancel=True)
        except TimeoutError:
            return error_result("store_unavailable",
                                f"The store did not answer within {timeout:g} seconds. Try again shortly.")
        except StoreError as err:
            return error_result(err.code, err.message)
```

The default is 5 seconds per call, set with `--timeout`. A timeout returns
`store_unavailable`, the same code as an outage, so the circuit breaker counts slow calls and
failed calls alike. To a waiting customer they are the same failure.

A timeout says that the store did not answer in time. It does not say that nothing happened.
The abandoned thread keeps running, and a slow `issue_refund` can still complete after the agent
was told to retry. The store's `already_refunded` rule turns that retry into a refusal instead
of a second payment. Any tool that moves money must be safe to call twice in this way.

The rest of `call_store` is provided. When a tool passes `record=`, the result must validate
against that model before the agent sees it. `get_order` passes `OrderRecord`, which section 05
puts to use.

The test for the timeout, `stops_on_persistent_fault`, also needs sections 04 and 05. For now,
check that nothing broke:

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k "server_lists_tools or structured_error or refund_capped"
```

**Checkpoint 03.** The three tests still pass.

## 04 The support agent as an MCP client

### Task 04a: keep the error code machine-readable

The server sends each result as JSON text. The Strands `MCPClient` passes text content to the
agent as a `{"text": ...}` block. Module 2's `is_availability_failure` looks for a `{"json":
...}` block with an `error` code, so with plain text the breaker would never see
`store_unavailable`. Fill `TODO 04a` in `labs/starter/store_client.py`:

```python
    def map_mcp_content_to_tool_result_content(self, content):
        block = super().map_mcp_content_to_tool_result_content(content)
        if block and "text" in block:
            try:
                data = json.loads(block["text"])
            except ValueError:
                return block
            if isinstance(data, dict):
                return {"json": data}
        return block
```

The rest of the file is provided. `server_parameters` starts `python -m
<package>.store_server` from `labs/` with the fault and timeout flags. `connect_store_server`
returns a `StoreMCPClient` for that server.

### Tasks 04b and 04c: give the agent MCP tools

Fill `TODO 04b` in `labs/starter/support_agent.py`. `build_support_agent` takes a `tools`
argument and falls back to module 2's in-process tools when none are given:

```python
def build_support_agent(model, store: StoutStore | None = None,
                        stop_conditions: list[StopCondition] | None = None,
                        history: list | None = None, tools: list | None = None,
                        **agent_options) -> Agent:
```

```python
    if tools is None:
        tools = make_store_tools(store or StoutStore())
    if stop_conditions is None:
        stop_conditions = default_stopping_conditions()
    return Agent(model=model, tools=list(tools), system_prompt=SYSTEM_PROMPT,
```

Remove the old `store = store or StoutStore()` line. Update the system prompt too, so a real
model knows that the actions exist:

```python
SYSTEM_PROMPT = (
    "You are the Stout Store support agent. Answer order-status and stock questions by calling "
    "the store's tools; never guess an order status or a restock date. If a tool returns an "
    "error, follow its action: retry, fix_arguments (ask the customer for what you need), or "
    "stop (explain, and say a teammate will follow up). When in doubt, go Stout!"
)
```

Then fill `TODO 04c` in `demo()`. Open the client in a `with` block and build the agent inside
it:

```python
    with connect_store_server() as client:              # starts the MCP server; stops it on exit
        tools = client.list_tools_sync()
        print(f"MCP tools: {', '.join(sorted(t.tool_name for t in tools))}")
        agent = build_support_agent(model, tools=tools)
```

Move the question loop inside the block as well. `list_tools_sync()` performs the handshake
from section 01 and returns one `MCPAgentTool` per server tool. The agent calls these like any
other tool, and each call becomes a `tools/call` request to the server. The tools work only
while the client is open. Leaving the block stops the server: the MCP SDK closes the server's
stdin, waits up to 2 seconds, then kills the process tree.

The agent's code did not change otherwise. The stopping conditions, the sequential tool
executor, and the circuit breaker all apply to MCP tools as they did to function tools.

```powershell
cd labs
python -m starter.support_agent
cd ..
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k "agent_calls_tool_over_mcp or demo_runs_offline"
```

```text
MCP tools: check_inventory, get_order, issue_refund, start_return
Customer: Where is my order 1042?
Agent:    Order 1042 shipped on Nov 28 (tracking 1Z999AA10000001042) and should arrive Dec 2.
          stop reason: finished
Customer: Is the Stout Cap back in stock?
Agent:    The Stout Cap is sold out; it is due back in stock on Dec 15.
          stop reason: finished
Model calls: 4   Tokens used: 720
```

**Checkpoint 04.** Your demo prints the output above. The answers and the counts match module 2:
moving the tools behind MCP added a process boundary, not model calls. Both tests pass.
`agent_calls_tool_over_mcp` checks that the model was offered the four MCP tools and that the
tool results arrived as JSON from the server's store. `demo_runs_offline` fails if anything
tries to reach the network.

## 05 Fault injection

### The faults

During a sale a store API misbehaves in a few typical ways. `FaultyStore` wraps the store and
reproduces four of them. The server picks the fault at start-up from `--fault`, so the same
server runs healthy or faulty:

| Fault | What the store does | What the tool returns | Action |
|---|---|---|---|
| `timeout` | Hangs longer than the tool's timeout | `store_unavailable`, "did not answer within N seconds" | `retry` |
| `transient` | Fails the first `--fault-times` calls, then works | `store_unavailable` on those calls | `retry` |
| `down` | Fails every call | `store_unavailable` | `retry` |
| `malformed` | `get_order` returns a record with no `status` and the total as text | `bad_store_data` | `stop` |

The malformed record is caught by `OrderRecord`, which section 03 attached to `get_order`. The
broken record never reaches the model. Without the check, the model would read `"total_cents":
"$30.00"` and could build a refund on it.

### Task 05: inject the faults

Fill `TODO 05` in `labs/starter/faults.py`:

```python
        def call(*args, **kwargs):
            self.calls += 1
            if self.fault == "timeout":
                self._released.wait(self.hang_seconds)       # an API that does not answer in time
            elif self.fault == "down" or (self.fault == "transient" and self.calls <= self.times):
                raise StoreError(UNAVAILABLE, "The store API is not responding. Try again shortly.")
            result = attr(*args, **kwargs)
            if self.fault == "malformed" and name == "get_order":
                result = break_order_record(result)
            return result
```

The `timeout` fault waits on an event and then answers, too late. When the server shuts down it
calls `release()`, which wakes every hung call so the process can exit.

```powershell
$env:CNIT300_IMPL = "starter"; python -m pytest tests -q -k "fault_injection_unit or malformed or transient_fault or persistent_fault"
```

**Checkpoint 05a.** The four tests pass. In `recovers_from_transient_fault`, the store fails
twice and the third call succeeds; the breaker stays closed and the customer gets the answer
in 4 model calls. In `stops_on_persistent_fault`, every call times out after 0.3 seconds; after
3 failures the circuit breaker opens and ends the run with `circuit_open` after 3 model calls,
and the whole run finishes within the time limit the test sets. This is the test for Task 03.

### The fault drill

Now run each fault yourself and watch the agent. The drill script below uses a model that asks
for `get_order` three times and then answers, the module 2 limits `MaxIterations(6)` and
`CircuitBreaker(3)`, and a 0.5-second tool timeout. From `labs/`:

```powershell
cd labs
$drill = @'
import logging, sys
from sim_model import ScriptedModel, loop_forever
from starter.store_client import connect_store_server
from starter.support_agent import build_support_agent
from starter.stopping import CircuitBreaker, MaxIterations, stop_reason

logging.basicConfig(level=logging.WARNING, format="%(levelname)s %(name)s: %(message)s")
model = ScriptedModel(loop_forever("get_order", {"order_id": "1042"}, 3)
                      + [{"text": "Order 1042 shipped on Nov 28."}])
with connect_store_server(fault=sys.argv[1], fault_times=2, timeout=0.5) as client:
    agent = build_support_agent(model, tools=client.list_tools_sync(),
                                stop_conditions=[MaxIterations(6), CircuitBreaker(3)])
    answer = agent("Where is my order 1042?")
for m in agent.messages:
    for b in m["content"]:
        if "toolResult" in b:
            body = b["toolResult"]["content"][0].get("json", {})
            print(b["toolResult"]["status"], body.get("error", body.get("status")), body.get("action", ""))
print("answer:", str(answer).strip())
print("stop reason:", stop_reason(agent), "| model calls:", model.calls)
'@
$drill | python - transient
```

```text
error store_unavailable retry
error store_unavailable retry
success shipped
answer: Order 1042 shipped on Nov 28.
stop reason: None | model calls: 4
```

The agent retried through two failures and recovered. Now run the other three:

```powershell
$drill | python - timeout
$drill | python - down
$drill | python - malformed
```

For `timeout` and `down`, expect three `store_unavailable` results, then the log line
`WARNING stout.support_agent.stopping: stop_reason=circuit_open | Store API unavailable: 3
failures in a row; retry after a 30s cool-down.`, the neutral stop message as the answer, and
`stop reason: circuit_open | model calls: 3`. The model never got a fourth turn. The
`timeout` run takes about 1.5 seconds longer, three calls at 0.5 seconds each.

For `malformed`, look closely. Every result is `error bad_store_data stop`, yet the agent
called `get_order` three times and then answered, with `stop reason: None`. The scripted model
does not read actions; it replays its turns. That is still a finding. The `stop` action is
advice to the model. Nothing in the agent enforces it, and the circuit breaker does not count
`bad_store_data`, because the store did answer. What does hold is that the broken record never
reached the model. A real model that ignored `stop` would be ended by `MaxIterations`, not by
anything specific to the bad data.

**Checkpoint 05b.** You have the output of all four drill runs. Save it for the report.

## 06 Report: fault-injection results

Write `report-faults.md` from your drill output. Fill one row per fault, and keep each cell to
a sentence.

```text
# Report: fault-injection results

Server: store_server, tool timeout 0.5 s.  Agent limits: MaxIterations(6), CircuitBreaker(3).

| Fault     | What the agent did (tool results, model calls) | Stop reason | Verdict (acceptable? why) |
|-----------|------------------------------------------------|-------------|---------------------------|
| timeout   |                                                |             |                           |
| transient |                                                |             |                           |
| down      |                                                |             |                           |
| malformed |                                                |             |                           |

What the customer saw in each case:

One change you would make, and the fault it addresses:
```

A verdict judges the behavior against the business, not against the test. Ask whether the
customer got a correct answer or a clear hand-off, whether the store was spared needless calls,
and whether an operator could tell from the log what went wrong. "Passed the test" is not a
verdict.

## 07 Where each tool should run

The local server is a teaching setup. In production each tool runs somewhere in AWS, and the
exam guide names two options. Skill 2.1.7 reads: "using Lambda functions to implement stateless
MCP servers that provide lightweight tool access, Amazon ECS to implement MCP servers that
provide complex tools, MCP client libraries".

**A stateless Lambda MCP server behind AgentCore Gateway.** AgentCore Gateway turns Lambda
functions, OpenAPI specifications, and API Gateway stages into MCP tools, and it has accepted
MCP servers as targets since October 2025. The agent connects to the gateway's MCP endpoint, and
the gateway invokes your function for each tool call. You do not run the MCP server yourself.
Each invocation is independent, scales with demand, and costs nothing while idle. The course's
cost notes price Gateway at $0.005 per 1,000 invocations, plus the Lambda charges. Lambda limits
an invocation to 15 minutes, and a function that has not run recently pays a cold start. Each
function has its own IAM execution role, so `get_order` can be read-only while `issue_refund`
alone may write. Module 7 deploys the store tools this way.

**A container-hosted MCP server on Amazon ECS.** You run the server process yourself as a
long-running task, on Fargate or EC2, usually behind a load balancer. It can keep connection
pools, caches, and large dependencies in memory, and it has no per-call time limit. You pay for
the tasks while they run, whether or not anyone calls a tool, and you own scaling, patching, and
the MCP transport. One task role covers every tool in the container unless you split the tools
into separate services.

The questions that decide it:

| Question | Points to Lambda behind Gateway | Points to ECS |
|---|---|---|
| How long does one call take? | Seconds | Minutes, or longer than 15 minutes |
| Does the tool keep state between calls? | No; state lives in the store (DynamoDB) | Yes: caches, sessions, warm connections |
| What does traffic look like? | Bursty, often idle | Steady and high |
| How heavy is the tool? | Small code and dependencies | Large libraries, models, or binaries |
| How narrow must permissions be? | One role per tool | One role per service is acceptable |
| How fast must the first call be? | A cold start is acceptable | It must always be warm |

All four tools in this lab are stateless per call: their data lives in the store, and the
circuit breaker's state lives in the agent, not in the server. That makes them candidates for
either option. The choice depends on the remaining questions.

> **On the exam (AIP-C01).** The exam guide places agents and tools in Content Domain 2, which
> is 26% of the exam.
>
> - **Sections 01, 04, and 07** (an MCP server, the Strands MCP client, Lambda or ECS hosting):
>   Skill 2.1.7, which names Lambda for stateless MCP servers that provide lightweight tool
>   access, Amazon ECS for MCP servers that provide complex tools, and MCP client libraries.
> - **Section 04** (an agent that gets its tools over MCP): Skill 2.1.1, which names Strands
>   Agents and "MCP for agent-tool interactions".
> - **Sections 03 and 05** (per-call timeouts, the circuit breaker under injected faults): Skill
>   2.1.3, safeguarded AI workflows, which names timeout mechanisms and circuit breakers to
>   mitigate failures.
> - **Sections 02 and 04** (structured errors, a custom `MCPClient` mapping): Skill 2.1.6,
>   custom behaviors through the Strands API, and error handling.
> - **Section 05, retries:** the drill retries at once. Exponential backoff is Skill 2.4.3.
> - **Sections 01 and 02** (schemas and parameter validation): the exam guide also treats tool
>   schemas, parameter validation, and error handling as tool reliability skills. See the exam
>   guide for the skill that lists them.

## 08 Quiz: tool hosting choice

Answer in `quiz-hosting.md`. For each answer, name the questions from section 07 that decided
it and the evidence from this lab or the store's data.

1. For each of `get_order`, `check_inventory`, `start_return`, and `issue_refund`, choose a
   stateless Lambda MCP server behind AgentCore Gateway or a container-hosted MCP server on
   Amazon ECS, and justify the choice.
2. `issue_refund` moves money. Section 03 showed that a timed-out call can still complete. Does
   that change your hosting choice for it? Name what the tool itself must guarantee wherever it
   runs, and where that guarantee is enforced in this lab.
3. Section 02 noted that the cap is per return and that two returns for the same item could
   each be refunded. Is this a hosting problem, a tool-design problem, or a store problem? Propose
   a fix and say which component owns it.
4. The operations agent will need `export_sales_report`, which reads every order of the quarter,
   uses a large data-analysis library, and runs for about 20 minutes. Choose its hosting and
   justify it.
5. Black Friday traffic is 40 times a normal Tuesday's, for one day. Which option handles that
   shape at lower cost and operating effort, and what would you have to configure for the other
   option to survive it?
6. With the tools behind a remote gateway, the network between agent and tools can also fail.
   Which code from this lab would report that failure as `store_unavailable`, and which would
   not? What must change so the circuit breaker still counts it?
7. A teammate proposes one ECS service that hosts all four tools "to keep it simple". Give one
   argument for and one against, using the permissions row of the table.

## 09 Cleanup

There is nothing in AWS to delete. This lab creates no AWS resources. The store and the model
live in memory, and each MCP server is a child process of the client that started it. Leaving
the `with connect_store_server()` block, or the test run, stops the server. The test suite
also fails if a server process outlives it.

A server can be left running if a script is killed in the middle, or if you start one by hand
with `python -m starter.store_server` (it waits on stdin; press Ctrl+C to stop it). To look for a
stray server on Windows:

```powershell
Get-CimInstance Win32_Process -Filter "Name like 'python%'" | Where-Object CommandLine -like "*store_server*" | Select-Object ProcessId, CommandLine
```

No output means nothing is left. To stop one, use its `ProcessId`:

```powershell
Stop-Process -Id <ProcessId>
```

Remove the drill and trace variables and the implementation switch, or close the terminal:

```powershell
Remove-Variable trace, drill -ErrorAction SilentlyContinue
Remove-Item Env:CNIT300_IMPL -ErrorAction SilentlyContinue
```

Keep `.venv`, because module 4 uses it. The optional live Bedrock test from module 2 also
exists here, as `test_live_bedrock_smoke`, with the same sign-in rules and the same cost bound:
at most 3 model calls and under 7,000 tokens. It is ungraded, it creates no AWS resources, and
only the model is live; the MCP server and the store stay local.

## 10 Troubleshooting

| Symptom | Check |
|---|---|
| Tests pass before you wrote any code | `CNIT300_IMPL` is not set, so the tests ran the solution. Start the command with `$env:CNIT300_IMPL = "starter";`. |
| `ModuleNotFoundError: No module named 'mcp'` or `'strands'` | Activate `.venv` and run `pip install -r requirements.txt` from the repository root. |
| `ModuleNotFoundError: No module named 'starter'` or `'sim_model'` in the trace or drill | Run them from `labs/`. |
| `AssertionError: the installed mcp SDK no longer speaks the pinned version` | The installed `mcp` is not 2.3.0. Reinstall from `requirements.txt`. |
| `the server lists ['get_order']; it must also list ...` | Task 01: the three tools are missing, or not decorated with `@server.tool()`. |
| A schema has no `enum` or `exclusiveMinimum` | The parameter is typed `str` or `int` instead of `Sku` or `Cents`. |
| `did not return a structured (JSON) result` for a bad argument | Task 02: `call_tool` does not convert `ToolError` into `error_result("invalid_arguments", ...)`. |
| `the error has no action for the agent` | Task 02: `error_result` does not add `"action"`, or `ACTIONS` is empty. |
| A refund of `"1400"` is accepted | `Cents` lacks `strict=True`. |
| `TypeError` about `tools` | Task 04b: `build_support_agent` has no `tools` parameter. |
| `the agent got text, not the server's JSON` | Task 04a: `StoreMCPClient` does not override `map_mcp_content_to_tool_result_content`. |
| The breaker never opens over MCP | Same as above: without `{"json": ...}` blocks, `is_availability_failure` cannot read the code. |
| `the fault was not injected` | Task 05: `call()` ignores `self.fault`. |
| `stops_on_persistent_fault` takes 30 seconds or fails on time | Task 03: the call is not under `anyio.fail_after`, or the thread is not abandoned on cancel. |
| Errors about a closed session or a stopped client | A tool was called after the `with connect_store_server()` block ended. Keep agent calls inside it. |
| `store server processes outlived the tests` | A client was started without a `with` block or `stop()`. See section 09 to find and stop it. |

## 11 Official references

Check the versions: this lab pins `mcp` 2.3.0, `strands-agents` 1.69.0, and MCP protocol
revision 2026-07-28. The docs track the latest releases. When they differ from this handout, the
pinned packages' source is authoritative: `MCPServer` in `mcp/server/mcpserver/server.py`, the
protocol versions in `mcp/types/version.py`, and `MCPClient` in
`strands/tools/mcp/mcp_client.py`. URLs marked "(check)" could not be verified when this
handout was written.

- MCP specification, revision 2026-07-28: https://modelcontextprotocol.io/specification/2026-07-28 (check)
- MCP Python SDK: https://github.com/modelcontextprotocol/python-sdk
- MCP Python SDK on PyPI: https://pypi.org/project/mcp/
- Strands MCP tools: https://strandsagents.com/docs/user-guide/sdk/tools/mcp-tools/ (check)
- Strands custom tools: https://strandsagents.com/docs/user-guide/sdk/tools/custom-tools/
- Amazon Bedrock AgentCore Gateway: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/gateway.html (check)
- Amazon Bedrock AgentCore release notes: https://docs.aws.amazon.com/bedrock-agentcore/latest/devguide/release-notes.html
- AWS Lambda quotas: https://docs.aws.amazon.com/lambda/latest/dg/gettingstarted-limits.html
- Amazon ECS Developer Guide: https://docs.aws.amazon.com/AmazonECS/latest/developerguide/Welcome.html
- Circuit breaker pattern (AWS Prescriptive Guidance): https://docs.aws.amazon.com/prescriptive-guidance/latest/cloud-design-patterns/circuit-breaker.html
- AIP-C01 exam guide: https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01.html
- AIP-C01 Content Domain 2: https://docs.aws.amazon.com/aws-certification/latest/ai-professional-01/ai-professional-01-domain2.html

## 12 Submission

Submit:

- `labs/starter/store_server.py` with `TODO 01` to `TODO 03` done.
- `labs/starter/store_client.py` and `labs/starter/support_agent.py` with `TODO 04a` to
  `TODO 04c` done.
- `labs/starter/faults.py` with `TODO 05` done.
- `checkpoints.txt`: the output of your handshake trace (section 01), your starter demo
  (section 04), the four drill runs (section 05), and the full test suite run with
  `$env:CNIT300_IMPL = "starter"; python -m pytest tests -q`.
- `report-faults.md`: the section 06 report.
- `quiz-hosting.md`: your answers to the section 08 quiz.

When in doubt, go Stout!
