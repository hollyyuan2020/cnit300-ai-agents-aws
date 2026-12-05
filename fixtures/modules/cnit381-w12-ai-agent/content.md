# Building an AI Network Agent

**Objectives:**
- Build an MCP tool server that exposes show, configure, and save operations on network devices through netmiko.
- Explain how an AI agent loop chooses tools, runs them through an MCP client, and returns the results to the model until it can answer.
- Configure and verify routing and interface changes on R1, R2, and SW1 by giving the agent plain-English requests.
- Build a live dashboard that reads interface status directly from the devices, and confirm it reflects a change made by the agent.
- Extend the web app to show each tool call's device output, and publish the app through a password-protected tunnel.

**Estimated time:** 90–120 minutes

You build two things: an **AI agent** where you type "give R2 a loopback" and watch the agent
write the IOS commands and apply them, and a **live dashboard** that pulls real interface status
from R1, R2, and SW1. Both run as one web app in your browser.

## Prerequisites
- The Week 9 network running in CML: R1, R2, SW1, and the Ubuntu node (module `cnit381-w9-ansible`).
- Familiarity with reading device state programmatically (module `cnit381-w11-restconf`).
- An Anthropic API key from your instructor.

> **The API key is temporary and shared.** Your instructor gives you a key (a long string of
> letters and dashes) at the start of class and disables it when class ends. Never paste it into a lab file, commit it
> to GitHub, or share it. Every request costs money and the whole class shares the key, so keep
> your test runs reasonable.

## How it fits together
Three pieces, each with one job:

| Piece | File | Job |
|---|---|---|
| MCP tool server | `net_mcp_server.py` | Holds the tools that touch the devices: run a show command, apply config, save config. It uses netmiko to SSH to the devices. It knows nothing about AI. |
| AI agent | inside `network_app.py` | Sends your request and the list of tools to the model. The model decides which tools to call and with what arguments; your code runs those calls on the server and sends the results back, until the model has an answer. |
| Web app | `network_app.py` | Streamlit draws the two pages in a browser and runs the agent when you click. The dashboard page skips the AI and reads the devices directly with netmiko. |

**MCP** (Model Context Protocol) is a standard way to offer tools to an AI model. The server
describes each tool (its name, what it does, and its arguments), and any MCP client can list and
call them. Here the client is your web app, and it talks to the server over a pipe (stdio).

## Steps

### Part 1: Set up the Ubuntu node
1. Start your Week 9 lab in CML. Everything runs on the Ubuntu node, the one machine that can
   reach the devices. Open a terminal on it and confirm the devices answer:
   ```bash
   ping -c 2 192.168.100.1     # R1
   ping -c 2 192.168.100.2     # R2
   ping -c 2 192.168.100.4     # SW1
   ```
2. Install everything this lab needs:
   ```bash
   pip3 install --break-system-packages "mcp>=1.25,<2" netmiko anthropic streamlit ntc-templates
   ```
   - `mcp` is the tool-server framework. It is pinned below version 2 because version 2 renamed
     the classes this lab uses.
   - `netmiko` handles SSH to the devices.
   - `anthropic` talks to the AI model.
   - `streamlit` turns the app into a web page.
   - `ntc-templates` lets netmiko turn `show ip interface brief` into a table for the dashboard.

   Ubuntu protects its own Python packages, and `--break-system-packages` overrides that. This is
   fine on a disposable lab node. On your own computer, use a virtual environment
   (`python3 -m venv`) instead.
3. Save your Anthropic key to a file. Do not type it on a command line with quotes, because
   pasting a long key into the CML console often breaks the quoting. Type this line, press
   Enter, paste the key, press Enter again, then press Ctrl+D:
   ```bash
   cat > ~/.anthropic_key
   chmod 600 ~/.anthropic_key      # only your user can read the key file
   ```
4. Load the key into your shell and check that it is set, without printing it:
   ```bash
   export ANTHROPIC_API_KEY=$(cat ~/.anthropic_key)
   echo "${ANTHROPIC_API_KEY:0:7}..."     # prints the first 7 characters of your key
   ```
5. Choose a password for your web app and set it. In Part 4 the app goes on a public URL,
   so the password is what stops anyone who finds the URL from using it:
   ```bash
   export APP_PASSWORD=choose-your-own-password
   ```

### Part 2: Build the MCP tool server
Paste this whole block, from `cat` down to and including the final `EOF`, into the terminal
in one go. It writes the file for you, so you skip the editor.

```bash
cat > net_mcp_server.py << 'EOF'
from mcp.server.fastmcp import FastMCP
from netmiko import ConnectHandler

mcp = FastMCP("net-tools")

DEVICES = {
    "R1":  {"host": "192.168.100.1"},
    "R2":  {"host": "192.168.100.2"},
    "SW1": {"host": "192.168.100.4"},
}
CREDS = {"device_type": "cisco_ios", "username": "cisco",
         "password": "cisco", "secret": "cisco"}

def _connect(device):
    return ConnectHandler(host=DEVICES[device]["host"], **CREDS)

@mcp.tool()
def list_devices() -> str:
    """List the network devices this server can reach."""
    return ", ".join(DEVICES)

@mcp.tool()
def run_show_command(device: str, command: str) -> str:
    """Run a 'show' command on a device (R1, R2, SW1) and return its output."""
    if device not in DEVICES:
        return f"Unknown device '{device}'."
    if not command.strip().startswith("show"):
        return "run_show_command only runs 'show' commands."
    if "\n" in command or "\r" in command:
        return "run_show_command runs one command at a time."
    conn = _connect(device)
    conn.enable()
    out = conn.send_command(command)
    conn.disconnect()
    return out

@mcp.tool()
def configure(device: str, config: str) -> str:
    """Apply IOS configuration to a device. 'config' is one or more IOS config
    commands separated by newlines, as typed in config mode (do not include
    'configure terminal'). Returns the device output."""
    if device not in DEVICES:
        return f"Unknown device '{device}'."
    conn = _connect(device)
    conn.enable()
    out = conn.send_config_set(config.splitlines())
    conn.disconnect()
    return out

@mcp.tool()
def save_config(device: str) -> str:
    """Save the running config to startup (write memory) on a device."""
    if device not in DEVICES:
        return f"Unknown device '{device}'."
    conn = _connect(device)
    conn.enable()
    out = conn.save_config()
    conn.disconnect()
    return out

if __name__ == "__main__":
    mcp.run(transport="stdio")
EOF
```

> **The quoted 'EOF' matters.** The single quotes around `EOF` stop the shell from changing
> anything inside the block (no `$` or backtick surprises), so the file lands exactly as written.
> Check it with `cat net_mcp_server.py`; you should see all four tools, properly indented.

**Reading the server.** Each function marked `@mcp.tool()` becomes a tool. Its name, type hints,
and docstring are what the model sees, so the docstring is the tool's instructions.
`send_config_set` takes a list of config lines, enters config mode, applies them, and exits. It
is the netmiko equivalent of typing `configure terminal`, the commands, then `end`. The agent
decides the commands; the tool only runs them. `run_show_command` refuses anything that does not start
with `show`, and it refuses text with more than one line. Without that second check, a request
like `show clock` followed by a new line and `write memory` would pass the first check, and
netmiko would send both lines to the device. With both checks, the model can only read with
this tool.

The username and password `cisco` are the CML lab defaults. They are fine for disposable lab
devices; never put real device credentials in a script.

### Part 3: Build the web app
Use the same method. Paste this whole block into the terminal, in the same folder as
`net_mcp_server.py`. It is one file with two pages.

```bash
cat > network_app.py << 'EOF'
import asyncio, hmac, os, sys
import streamlit as st
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from anthropic import Anthropic
from netmiko import ConnectHandler

MODEL = "claude-haiku-5-5"   # low-cost model
MAX_ROUNDS = 10              # stop a runaway request from running up the bill

DEVICES = {
    "R1":  {"host": "192.168.100.1"},
    "R2":  {"host": "192.168.100.2"},
    "SW1": {"host": "192.168.100.4"},
}
CREDS = {"device_type": "cisco_ios", "username": "cisco",
         "password": "cisco", "secret": "cisco"}

SYSTEM = (
    "You inspect and configure a small Cisco lab (routers R1 and R2, switch "
    "SW1) from plain-English requests. The devices run classic IOS on CML; "
    "interfaces are named like Ethernet0/0. To change a device, call "
    "configure(device, config) with the exact IOS commands (no 'configure "
    "terminal'). To read state, use run_show_command with a 'show' command. "
    "After a change, verify it with a show command. Be precise with interface "
    "names and subnet masks."
)

# ---------------- Page 1: the agent ----------------
async def run_agent(question):
    """Run the agent once; return (steps, answer). steps = (tool, args, output)."""
    steps = []
    params = StdioServerParameters(command=sys.executable,
                                   args=["net_mcp_server.py"])
    async with stdio_client(params) as (read, write):
        async with ClientSession(read, write) as session:
            await session.initialize()
            mcp_tools = (await session.list_tools()).tools
            tools = [{"name": t.name, "description": t.description or "",
                      "input_schema": t.inputSchema} for t in mcp_tools]
            client = Anthropic()
            messages = [{"role": "user", "content": question}]
            answer = f"Stopped after {MAX_ROUNDS} rounds of tool calls."
            for _ in range(MAX_ROUNDS):
                resp = client.messages.create(model=MODEL, max_tokens=16000,
                                               output_config={"effort": "low"},
                                               system=SYSTEM, messages=messages,
                                               tools=tools)
                if resp.stop_reason != "tool_use":
                    answer = "".join(b.text for b in resp.content
                                     if b.type == "text")
                    if not answer:
                        answer = f"(no answer - stop reason: {resp.stop_reason})"
                    break
                messages.append({"role": "assistant", "content": resp.content})
                results = []
                for b in resp.content:
                    if b.type == "tool_use":
                        r = await session.call_tool(b.name, b.input)
                        out = r.content[0].text if r.content else ""
                        steps.append((b.name, b.input, out))
                        results.append({"type": "tool_result",
                                        "tool_use_id": b.id, "content": out})
                messages.append({"role": "user", "content": results})
    return steps, answer

def show_agent():
    st.title("Network Agent")
    st.write("Ask the agent to inspect or configure the lab (R1, R2, SW1) in plain English.")
    question = st.text_input("What do you want to do?",
                             placeholder="Give R2 a loopback 22 with IP 10.0.0.22/32")
    if st.button("Run") and question:
        with st.spinner("The agent is working..."):
            try:
                steps, answer = asyncio.run(run_agent(question))
            except Exception as e:
                st.error(f"Error: {e}")
                st.stop()
        if steps:
            st.subheader("What the agent did")
            for name, args, output in steps:
                st.write(f"Called `{name}` with `{args}`")
                # TODO (your turn): show the device output in an expander here
        st.subheader("Answer")
        st.write(answer)

# ---------------- Page 2: live dashboard ----------------
def pull_interfaces(device):
    conn = ConnectHandler(host=DEVICES[device]["host"], **CREDS)
    conn.enable()
    data = conn.send_command("show ip interface brief", use_textfsm=True)
    conn.disconnect()
    return data

def show_dashboard():
    st.title("Live Network Dashboard")
    st.write("Live interface status pulled from the real devices. Click Refresh to update.")
    st.button("Refresh")
    for device in DEVICES:
        st.subheader(device)
        try:
            data = pull_interfaces(device)
        except Exception as e:
            st.error(f"{device}: cannot reach device ({e})")
            continue
        if isinstance(data, list) and data:
            up = sum(1 for r in data if str(r.get("proto", "")).lower() == "up")
            st.metric("Interfaces up", f"{up} of {len(data)}")
            st.dataframe(data)
        else:
            st.code(data)

# ---------------- password gate ----------------
def password_ok():
    """Ask for APP_PASSWORD before showing any page. The tunnel URL is public."""
    expected = os.environ.get("APP_PASSWORD", "")
    if not expected:
        st.error("Set APP_PASSWORD in the terminal before starting the app.")
        return False
    if st.session_state.get("authed"):
        return True
    entered = st.text_input("Password", type="password")
    if entered and hmac.compare_digest(entered.encode(), expected.encode()):
        st.session_state["authed"] = True
        st.rerun()
    if entered:
        st.error("Wrong password.")
    return False

# ---------------- navigation ----------------
def main():
    st.set_page_config(page_title="Network Tools", layout="wide")
    if not password_ok():
        st.stop()
    page = st.sidebar.radio("Page", ["Network Agent", "Live Dashboard"])
    if page == "Network Agent":
        show_agent()
    else:
        show_dashboard()

if __name__ == "__main__":
    main()
EOF
```

**How it works.**
- **The agent loop.** `run_agent` starts the MCP server, asks it for its tools, and sends your
  request plus the tool list to the model. When the model replies with `stop_reason` `tool_use`,
  the code runs each requested tool on the server, records it as a step, and sends the results
  back as `tool_result` blocks. When the model stops asking for tools, its text is the answer.
  The model's whole reply, `resp.content`, goes back into `messages` unchanged. That includes
  any reasoning (thinking) blocks, which the model needs to continue correctly.
- **Limits.** `MAX_ROUNDS` caps one request at 10 model calls, so a confused request cannot
  loop and run up the bill. `max_tokens` is 16000 because the model's reasoning counts toward
  that limit, and `effort: low` keeps each request fast and inexpensive.
- **The dashboard** does not use the AI. `pull_interfaces` calls netmiko with
  `use_textfsm=True`, which turns `show ip interface brief` into rows, so the page can count
  what is up and show a table.
- **The sidebar** (`st.sidebar.radio`) switches between the two pages, which makes it a
  multi-page app.
- **The password gate.** `password_ok()` shows only a password box until you enter the value
  of `APP_PASSWORD`. `hmac.compare_digest` compares the two strings safely. `st.session_state`
  remembers that you logged in, and `st.rerun()` redraws the page. This is basic protection
  for a lab, not real user accounts.
- **`main()`** runs only when Streamlit starts the file, because Streamlit runs it as
  `__main__`. That lets other code import the functions without drawing the page.

> **One run per click.** The agent is async (it talks to the MCP server over a pipe), so the
> click handler runs it with `asyncio.run(run_agent(question))`. Each click is a fresh agent run
> with no memory of the last one. If the agent ends by asking "Want me to set that up?", typing
> "yes" will not work. Give the full instruction in one request instead.

### Part 4: Start the app and open it through a tunnel
The app runs on the Ubuntu node, but your laptop usually cannot reach that node directly. The
node can reach the internet, so you start the app locally and expose it with a Cloudflare quick
tunnel. The node dials out to Cloudflare, and Cloudflare gives you a public URL to open in any
browser.

1. Confirm Streamlit is installed:
   ```bash
   python3 -m streamlit version
   ```
2. In the same terminal where you exported `ANTHROPIC_API_KEY` and `APP_PASSWORD`, start the app
   in the background (so you keep the terminal) and headless (so it does not stop to ask for an
   email):
   ```bash
   nohup python3 -m streamlit run network_app.py --server.address 0.0.0.0 --server.headless true > streamlit.log 2>&1 &
   ```
3. Wait a few seconds, then confirm it is serving:
   ```bash
   sleep 5
   curl -s http://127.0.0.1:8501 | head
   ```
   HTML coming back means Streamlit is up. "Connection refused" means it is not; run
   `cat streamlit.log` to see the error (a missing module, or a Python traceback).
4. Download the Cloudflare tunnel tool (one time) and make it runnable:
   ```bash
   wget https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-linux-amd64 -O cloudflared
   chmod +x cloudflared
   ```
5. Start the tunnel, pointing at the app:
   ```bash
   ./cloudflared tunnel --url http://127.0.0.1:8501
   ```
   Use `127.0.0.1`, not `localhost`. On this node `localhost` resolves to the IPv6 address
   `::1`, but Streamlit listens on IPv4, so `localhost` gives a 502 "bad gateway."
6. `cloudflared` prints a box with a public URL like
   `https://two-random-words.trycloudflare.com`. Open it in your browser and enter your
   `APP_PASSWORD`. The Network Agent page loads.

> **The URL is public, and it changes.** Anyone with the URL reaches your app, which is why it
> has a password; do not share the URL or the password. Streamlit runs in the background and
> `cloudflared` runs in this terminal; close the terminal or stop `cloudflared` and the page
> stops working. Each restart of `cloudflared` gives a new URL, and the old one fails with
> Cloudflare "error 1033". When you finish, stop both: `pkill -f streamlit`, and Ctrl+C the
> tunnel.

### Part 5: Use the Agent page
Type a request and click **Run**. The page shows each tool the agent called, then its answer.
The first run is slow because netmiko is opening SSH sessions, so give it a few seconds.

1. **Read something.** This confirms the whole chain works before you change anything:
   ```
   Is EIGRP up between R1 and R2, and what are their loopbacks?
   ```
2. **Build something.** Use this sample prompt or write your own:
   ```
   On R1 and R2 create loopback 0 (R1 10.0.0.1/32, R2 10.0.0.2/32), then enable EIGRP 100
   advertising the loopbacks and 192.168.100.0/24 on both. Then show the EIGRP neighbors.
   ```
3. **Check your work** by asking the agent to read it back:
   ```
   Show me the EIGRP routing table on R1 and R2.
   ```
4. **Do several unrelated things at once:**
   ```
   Put the description Link-to-SW1 on R1 Ethernet0/0 and create VLAN 50 named LAB on SW1.
   ```

Each run lists the `Called configure(...)` and `Called run_show_command(...)` steps and the
agent's summary: your English, turned into real configuration.

**Screenshot 1:** the Agent page after a configure request, showing the steps and the answer.

> **It applies changes directly.** The agent changes the device the moment you click Run, with
> no confirmation. These are disposable CML devices, so that is acceptable here. If a request
> breaks something, stop, wipe, and start the node, then reload your config. Never point a
> direct-apply agent at production equipment.

### Part 6: Your turn: show the device output
The Agent page lists each tool call but not what the device returned. Replace the
`# TODO (your turn)` line in `show_agent()` so that each step also shows its `output` inside a
collapsible section. Use `st.expander` (a container you open with a click) and `st.code` (which
shows text in a fixed-width font). `cloudflared` is still running in your first terminal, so
open a second terminal on the Ubuntu node. The new terminal does not have your key or password
yet, so set both again, then restart the app:
```bash
export ANTHROPIC_API_KEY=$(cat ~/.anthropic_key)
export APP_PASSWORD=choose-your-own-password     # the same password as in Part 1
pkill -f streamlit
nohup python3 -m streamlit run network_app.py --server.address 0.0.0.0 --server.headless true > streamlit.log 2>&1 &
```
The tunnel keeps running, so the URL stays the same.

**Screenshot 2:** a run with one expander open, showing the device output.

### Part 7: Use the Live Dashboard page
1. Switch to **Live Dashboard** in the sidebar. It connects to R1, R2, and SW1 and shows, for
   each device, how many interfaces are up and a table from `show ip interface brief`.
2. On the Agent page, make a change you can see (for example, shut an interface), then return
   to the dashboard and click **Refresh**. The dashboard shows the real, current state because
   it reads the devices every time it loads, not a saved file.

**Screenshot 3:** the Live Dashboard showing the interfaces of all three devices.

### Part 8: Update your 381 repository
Open your repository's `README.md` and add a Week 12 section: what you built, what you
learned, and anything that tripped you up. Edit this example to match your own experience:
```markdown
## Week 12 — AI Network Agent Web App

**What I built:** A Streamlit web app on my CML Ubuntu node: an AI agent page that
configures R1, R2, and SW1 from plain-English requests, and a live dashboard that shows
interface status pulled from the devices.

**What I learned:** How an MCP tool server, an AI model, and a web page fit together.
The agent calls tools in a loop, and the dashboard reads the devices live instead of
from a saved file.
```
Commit and push the change.

**Screenshot 4:** your repository's `README.md` on GitHub with the Week 12 section.

## Verify
- `curl -s http://127.0.0.1:8501 | head` returns HTML.
- The tunnel URL asks for a password, and the app opens only with your `APP_PASSWORD`.
- A read request lists `run_show_command` steps; a change request lists `configure` steps
  followed by a verifying `run_show_command`.
- After you shut an interface through the agent, the dashboard shows it down on Refresh.

## Troubleshooting
- **`streamlit: command not found`.** The launcher is not on your PATH. Use
  `python3 -m streamlit run ...`, not `streamlit run ...`.
- **The page says "Set APP_PASSWORD".** Streamlit was started from a terminal without it.
  Run `export APP_PASSWORD=...`, then restart Streamlit (`pkill -f streamlit` and start it again).
- **The tunnel shows 502 bad gateway.** Streamlit is not answering. Either it is not running
  (check `curl -s http://127.0.0.1:8501 | head` and `cat streamlit.log`), or you pointed
  `cloudflared` at `localhost` instead of `127.0.0.1`.
- **Cloudflare error 1033, or the page will not resolve.** You are opening an old URL. Use the
  one in the current `cloudflared` box.
- **Streamlit seems to hang on the first run.** It is waiting at the email prompt. Start it
  with `--server.headless true`, as shown.
- **An error about the API key on the Agent page.** The key is not set in the terminal you
  started Streamlit from. Run `export ANTHROPIC_API_KEY=$(cat ~/.anthropic_key)` there and
  restart the app.
- **`authentication_error` / 401.** The key is wrong or has been disabled. Save it again to
  `~/.anthropic_key`, run the `export` again, or ask your instructor.
- **`overloaded_error` / 529.** The service is briefly busy. Wait a few seconds and click Run
  again. The dashboard does not use the AI, so it still works.
- **`rate_limit_error` / 429.** Too many requests in a short time (the whole class shares one
  key). Wait a little, then try again with fewer test runs.
- **The answer says "Stopped after 10 rounds".** The request was too open-ended. Split it into
  smaller, specific requests.
- **The dashboard shows raw text instead of a table.** `ntc-templates` is not installed. Run
  `pip3 install --break-system-packages ntc-templates`. The page still shows the output, just
  not as a table.
- **The dashboard says it cannot reach a device.** That device is down or SSH is off. Confirm
  it is green in CML and that `ssh cisco@192.168.100.1` works from the node.
- **`ModuleNotFoundError: No module named 'mcp.server.fastmcp'`.** MCP version 2 was installed.
  Re-run the install line from Part 1, which pins `mcp` below version 2.
- **Any other `ModuleNotFoundError`.** A library did not install. Re-run the install line from Part 1.

## Submit
Submit four screenshots to the CNIT 381 Week 12 labs dropbox:
1. The Agent page after a configure request, showing the steps and the answer (objectives 2, 3).
2. A run with your device-output expander open (objective 5).
3. The Live Dashboard showing all three devices' interfaces (objective 4).
4. Your repository's `README.md` with the Week 12 section (weekly course log).

The MCP server (objective 1) is exercised by every run in screenshots 1 and 2.
