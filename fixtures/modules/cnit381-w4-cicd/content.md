# Build a Network Config Pipeline with Git, Docker, and CI/CD

**Objectives:**
- Generate device configurations from a YAML intent file using a Jinja2 template and a Python generator.
- Package the config generator as a Docker image and run it in a container.
- Make a change on a feature branch, commit it, and merge it into main through a pull request.
- Configure a GitHub Actions workflow that regenerates and validates the configs on every push and publishes them as a downloadable artifact.
- Diagnose a failed pipeline run caused by a duplicate IP address and correct the intent file so the run passes.

**Estimated time:** 75–90 minutes

Instead of writing device configs by hand, you keep the network's intent in one small
file and let a script generate the configs. In this lab you use three tools together:
Git to manage the change, Docker to package the generator so it runs anywhere, and
CI/CD to regenerate and validate the configs every time the intent changes.

## Prerequisites
- Your CNIT-381 GitHub repository from Week 1, cloned to your laptop.
- Git, VS Code, Python 3, and Docker Desktop installed.

## How the pipeline fits together
The project has three inputs and one output:

| File | Role |
|---|---|
| `devices.yml` | The **intent**: device names, interfaces, and IP addresses. |
| `template.j2` | The **shape** of a device config. |
| `generate.py` | The **engine**: reads the intent, validates it, and fills the template. |
| `configs/` | The **output**: one `.cfg` file per device. |

You edit `devices.yml`. `generate.py` validates it and fills `template.j2`. Real device
configs come out in `configs/`. The pipeline runs `generate.py` on every push. A good
change produces the configs as a downloadable artifact. A bad change (a duplicate or
invalid IP) makes the script exit non-zero, which fails the run.

## Steps

### Part 1: Start the project (Git)
1. Go into your repo, create a branch, and create the project folder:
   ```bash
   cd ~/cnit381/CNIT-381
   git switch -c config-pipeline
   mkdir config-pipeline
   cd config-pipeline
   code devices.yml
   ```
2. In `config-pipeline/`, create the four source files below. Press Ctrl+S to save each.

   **`devices.yml`** (the network intent)
   ```yaml
   devices:
     - name: r1
       interfaces:
         - name: GigabitEthernet0/0
           description: Uplink to core
           ip: 192.168.10.1
           mask: 255.255.255.0
         - name: GigabitEthernet0/1
           description: Users
           ip: 192.168.20.1
           mask: 255.255.255.0
     - name: sw1
       interfaces:
         - name: Vlan10
           description: Management
           ip: 192.168.10.2
           mask: 255.255.255.0
   ```

   **`template.j2`** (the config template)
   ```jinja
   hostname {{ device.name }}
   !
   {% for intf in device.interfaces -%}
   interface {{ intf.name }}
    description {{ intf.description }}
    ip address {{ intf.ip }} {{ intf.mask }}
    no shutdown
   !
   {% endfor -%}
   ```

   **`generate.py`** (the generator and validator)
   ```python
   import sys, ipaddress
   from pathlib import Path
   import yaml
   from jinja2 import Template

   INTENT = Path("devices.yml")
   TEMPLATE = Path("template.j2")
   OUT = Path("configs")

   def load_intent():
       return yaml.safe_load(INTENT.read_text())

   def validate(devices):
       errors, seen = [], {}
       for dev in devices:
           for intf in dev.get("interfaces", []):
               ip = intf["ip"]
               try:
                   ipaddress.ip_address(ip)
               except ValueError:
                   errors.append(f"{dev['name']} {intf['name']}: invalid IP {ip}")
                   continue
               if ip in seen:
                   errors.append(f"duplicate IP {ip} on {dev['name']} {intf['name']} and {seen[ip]}")
               else:
                   seen[ip] = f"{dev['name']} {intf['name']}"
       return errors

   def main():
       devices = load_intent()["devices"]
       errors = validate(devices)
       if errors:
           print("VALIDATION FAILED:")
           for e in errors:
               print("  -", e)
           sys.exit(1)
       tmpl = Template(TEMPLATE.read_text())
       OUT.mkdir(exist_ok=True)
       for dev in devices:
           cfg = tmpl.render(device=dev)
           (OUT / f"{dev['name']}.cfg").write_text(cfg)
           print(f"--- configs/{dev['name']}.cfg ---")
           print(cfg)
       print(f"OK - generated {len(devices)} device config(s)")

   if __name__ == "__main__":
       main()
   ```

   **`requirements.txt`**
   ```
   Jinja2==3.1.6
   PyYAML==6.0.4
   ```
3. Create `.gitignore` with these two lines:
   ```
   configs/
   venv/
   ```
   The generator creates `configs/`, and generated output is not source. You track the
   intent and the generator, not what they produce. `venv/` is the virtual environment
   you create in Part 2; it is large and specific to your machine, so it stays out of Git.

**Reading the template.** `{{ device.name }}` inserts the device name, so the first line
becomes `hostname r1`. The `{% for intf in device.interfaces %}` … `{% endfor %}` loop
repeats the interface block once per interface. `{{ intf.name }}`, `{{ intf.ip }}`, and
`{{ intf.mask }}` are filled from each interface. The dash in `-%}` removes the blank
line the loop would otherwise leave. You write the template once, and it works for any
number of devices and interfaces.

**Reading the generator.** `generate.py` does three things in order:
1. `load_intent()` reads `devices.yml`.
2. `validate()` checks every interface IP with `ipaddress.ip_address()` and records each
   IP it has seen. An invalid IP or a repeated IP is added to the error list.
3. If there are errors, `main()` prints `VALIDATION FAILED:` and the errors, then calls
   `sys.exit(1)`. Otherwise it renders one config per device into `configs/`.

### Part 2: Run it locally
1. Create a virtual environment, install the requirements, and run the generator:
   ```bash
   python -m venv venv
   source venv/Scripts/activate
   pip install -r requirements.txt
   python generate.py
   ```
   Use the activate command for your shell:

   | Shell | Command |
   |---|---|
   | macOS / Linux | `source venv/bin/activate` |
   | Windows (Git Bash) | `source venv/Scripts/activate` |
   | Windows (PowerShell / CMD) | `venv\Scripts\activate` |
2. Open `configs/r1.cfg`. It should contain:
   ```
   hostname r1
   !
   interface GigabitEthernet0/0
    description Uplink to core
    ip address 192.168.10.1 255.255.255.0
    no shutdown
   !
   interface GigabitEthernet0/1
    description Users
    ip address 192.168.20.1 255.255.255.0
    no shutdown
   !
   ```
   You edited one small intent file, and the generator wrote the full config for every
   device. Adding a device to the intent file adds its config.

### Part 3: Containerize the generator (Docker)
1. Create a file named exactly `Dockerfile` (capital D, no extension) in
   `config-pipeline/`, next to `generate.py`:
   ```dockerfile
   FROM python:3.11-slim
   WORKDIR /app
   COPY requirements.txt .
   RUN pip install --no-cache-dir -r requirements.txt
   COPY generate.py template.j2 devices.yml ./
   CMD ["python", "generate.py"]
   ```
   It starts from a small Python image, installs the requirements, copies the three
   project files, and runs `generate.py`.
2. Start Docker Desktop and wait until it reports "Docker Desktop is running".
3. Build the image and run it:
   ```bash
   docker build -t config-pipeline .
   docker run --rm config-pipeline
   ```
   The container prints both configs and `OK - generated 2 device config(s)`. Anyone
   with this image can generate the configs without setting up Python. That is what
   the pipeline will do on GitHub's servers.

### Part 4: Commit and merge through a pull request (Git)
1. Stage, commit, and push the branch:
   ```bash
   git add .
   git commit -m "Add config pipeline: intent, template, generator, Dockerfile"
   git push -u origin config-pipeline
   ```
2. On GitHub, open a pull request from `config-pipeline` into `main`, then merge it.

   **Screenshot 1:** the pull request page showing it **Merged** from
   `config-pipeline` into `main`.
3. Switch back to `main` and pull:
   ```bash
   git switch main
   git pull origin main
   ```

### Part 5: Automate it (CI/CD)
1. On GitHub, in your repository, click **Add file**, then **Create new file**.
2. Name the file `.github/workflows/config-ci.yml` and enter this workflow:
   ```yaml
   name: Config Pipeline

   on:
     push:
     pull_request:

   permissions:
     contents: read

   jobs:
     generate:
       runs-on: ubuntu-latest
       steps:
         - uses: actions/checkout@v7
         - uses: actions/setup-python@v7
           with:
             python-version: "3.11"
         - name: Install tools
           run: python -m pip install -r config-pipeline/requirements.txt
         - name: Generate and validate configs
           run: |
             cd config-pipeline
             python generate.py
         - name: Upload the generated configs
           uses: actions/upload-artifact@v7
           with:
             name: device-configs
             path: config-pipeline/configs/
   ```
   On every push and pull request it checks out the repo, sets up Python 3.11 (the
   same version as the Docker image, so CI and the container behave alike), installs
   the requirements,
   runs `generate.py` from `config-pipeline/`, and uploads `config-pipeline/configs/`
   as an artifact named `device-configs`. `permissions: contents: read` gives the
   workflow only the access it needs: it reads the repo and never writes to it.
3. Commit it to `main`. Open the **Actions** tab and watch **Config Pipeline** run.
4. On the finished run, scroll to **Artifacts** and download `device-configs`. It
   contains `r1.cfg` and `sw1.cfg`.

   **Screenshot 2:** the passing **Config Pipeline** run with the `device-configs`
   artifact listed.

If validation fails, the run fails and no artifact is produced.

### Part 6: Break the pipeline and fix it
1. On GitHub, open `config-pipeline/devices.yml`, click the pencil, and give `sw1` the
   same IP as `r1` by changing its `Vlan10` IP:
   ```yaml
   ip: 192.168.10.1   # same as r1 - a duplicate
   ```
2. Commit to `main`. In the Actions tab the new run fails. Open the failed step:
   ```
   VALIDATION FAILED:
     - duplicate IP 192.168.10.1 on sw1 Vlan10 and r1 GigabitEthernet0/0
   ```
3. Change the IP back to `192.168.10.2` and commit. The run passes again.

   **Screenshot 3:** the Actions tab listing the failed run followed by the passing run.

The pipeline caught a mistake that is easy to make and hard to see by eye (two devices
sharing an IP) before it reached the network. That is why validation belongs in the
pipeline.

### Part 7: Update your weekly README
On GitHub, open `README.md` on `main`, click the pencil, add this week's entry, and
commit to `main`:
```markdown
## Week 4
Built a network config pipeline: an intent file plus a generator, containerized,
with CI/CD that regenerates and validates the configs on every change.
```

Parts 5, 6, and 7 were all committed on GitHub, so your laptop's copy is now behind.
Bring it up to date:
```bash
git checkout main
git pull
```
`git log --oneline -3` should now show your README commit at the top.

**Screenshot 4:** `README.md` on `main` with the Week 4 entry.

## Verify
- `python generate.py` prints `OK - generated 2 device config(s)`, and `configs/r1.cfg`
  matches the listing in Part 2.
- `docker run --rm config-pipeline` prints the same output.
- The Actions tab shows a passing **Config Pipeline** run with the `device-configs`
  artifact listed.
- With the duplicate IP in place, the run fails with the `VALIDATION FAILED` message.
  After you fix it, the run passes.

## Troubleshooting
- **The workflow never runs.** The file must be at exactly
  `.github/workflows/config-ci.yml`.
- **"No such file or directory: devices.yml" in the pipeline.** The workflow runs from
  `config-pipeline/`. Confirm your files are in that folder in the repo.
- **docker build: "failed to read dockerfile".** The `Dockerfile` must be in
  `config-pipeline/`, named exactly `Dockerfile`, with no `.txt` extension.
- **A merge opens the Vim editor** (a screen of `~` asking for a message). Press `Esc`,
  type `:wq`, and press Enter.

## Submit
Submit four screenshots to the CNIT 381 labs dropbox:
1. The merged pull request from `config-pipeline` into `main` (objective 3).
2. A passing Config Pipeline run with the `device-configs` artifact listed (objectives 1, 4).
3. The Actions tab showing the failed duplicate-IP run followed by the passing run (objective 5).
4. `README.md` on `main` with the Week 4 entry (weekly course log).

Optional: a screenshot of `docker run --rm config-pipeline` printing
`OK - generated 2 device config(s)` (objective 2).
