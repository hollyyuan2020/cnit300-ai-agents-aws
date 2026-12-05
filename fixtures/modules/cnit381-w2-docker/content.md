# Containerize a Network Tool with Docker

**Objectives:**
- Install Docker Desktop and verify it by running the hello-world container.
- Run a pre-built image with a published port, then inspect, enter, stop, and remove the container.
- Write a Dockerfile that packages a Python web tool and build an image from it.
- Run the containerized tool on a published port and verify its PASS and FAIL results over HTTP.
- Tag and push an image to Docker Hub with an access token, then pull it back and run it.

**Estimated time:** 60–75 minutes

A container packages a program together with everything it needs to run: the language
runtime, the libraries, and the files. Anyone with the image can run the program the same
way on any machine that has Docker. In this lab you containerize a small web tool that reads
a device list and reports duplicate IP addresses, run it on your laptop, and publish the
image to Docker Hub so it can be pulled and run anywhere.

## Prerequisites
- Your CNIT-381 GitHub repository from Week 1, cloned to your laptop.
- Git and VS Code installed.
- Windows 11 23H2 or Windows 10 22H2 (or later), or macOS/Linux. Part 1 installs Docker Desktop.

## Steps

### Part 1: Install and verify Docker
On Windows, install Docker Desktop. It includes the Docker engine, the `docker` command,
and Docker Compose, and it runs Linux containers inside WSL 2.

1. Open PowerShell as Administrator, install WSL 2, and restart if prompted:
   ```powershell
   wsl --install
   wsl --update
   wsl --version        # confirm WSL 2 is installed
   ```
2. Download Docker Desktop from <https://www.docker.com/products/docker-desktop/> and run
   the installer. Keep **Use WSL 2 instead of Hyper-V** selected.
3. Restart Windows if asked, then start Docker Desktop from the Start menu. The first start
   takes a little longer while Docker sets up its WSL environment.
4. In Docker Desktop, open **Settings → General** and confirm **Use the WSL 2 based engine**
   is on.
5. Verify Docker in a terminal (PowerShell or the VS Code terminal):
   ```bash
   docker --version           # e.g. Docker version 29.x.x
   docker run hello-world     # downloads a tiny image and prints a success message
   ```
   A working install prints `Hello from Docker!`.

> **"Cannot connect to the Docker daemon"?** Docker Desktop is not running. Start it, wait
> for the whale icon to settle, and try again.

> **macOS or Linux:** download the installer for your system from docker.com. The `docker`
> commands in this lab are the same on every platform.

### Part 2: Warm up with a pre-built image
Before you build your own image, run someone else's. This shows how pulling, port
publishing, and container management work.

1. Pull and run the nginx web server, mapping host port 8080 to the container's port 80:
   ```bash
   docker pull nginx
   docker run -d -p 8080:80 --name web nginx
   ```
   `-d` runs the container in the background, `-p 8080:80` publishes container port 80 on
   host port 8080, and `--name web` names the container. Open <http://localhost:8080> to see
   the nginx welcome page.
2. Inspect the container and open a shell inside it:
   ```bash
   docker ps                    # list running containers
   docker logs web              # show the container's output
   docker exec -it web bash     # open a shell inside the container
   ls /etc/nginx/               # (inside the container) look around
   exit                         # leave the container shell
   ```
3. Stop and remove it:
   ```bash
   docker stop web
   docker rm web
   ```

### Part 3: Set up the project
1. Go into your CNIT-381 repository and create a project folder:
   ```bash
   cd ~/cnit381/CNIT-381
   mkdir docker-practice
   cd docker-practice
   code .                       # open the folder in VS Code
   ```
2. (Optional) Create `notes.md` to track your progress:
   ```markdown
   # Docker Practice Notes

   - [ ] Ran a pre-built container
   - [ ] Built a custom image
   - [ ] Ran the IP checker in a container
   - [ ] Published the image to Docker Hub
   ```

### Part 4: Create the application files
The tool is a small Flask web app. It reads a list of devices and flags any IP address
that appears more than once. Create these four files in `docker-practice/`.

**`devices.txt`** (one device name and IP per line)
```
r1 10.0.0.1
r2 10.0.0.2
sw1 10.0.0.3
```

**`app.py`** (the web tool)
```python
from flask import Flask
from collections import Counter

app = Flask(__name__)

def load_devices(path="devices.txt"):
    devices = []
    with open(path) as f:
        for line in f:
            line = line.strip()
            if line:
                name, ip = line.split()
                devices.append((name, ip))
    return devices

def find_duplicates(devices):
    counts = Counter(ip for _, ip in devices)
    return sorted(ip for ip, n in counts.items() if n > 1)

@app.route("/")
def index():
    devices = load_devices()
    dupes = find_duplicates(devices)
    rows = "".join(f"<tr><td>{n}</td><td>{ip}</td></tr>" for n, ip in devices)
    if dupes:
        status = f"<p style='color:red'>FAIL - duplicate IP(s): {', '.join(dupes)}</p>"
    else:
        status = "<p style='color:green'>PASS - all device IPs are unique</p>"
    return f"<h1>CNIT 381 IP Checker</h1>{status}<table border='1'>{rows}</table>"

@app.route("/check")
def check():
    dupes = find_duplicates(load_devices())
    return {"duplicates": dupes, "ok": len(dupes) == 0}

if __name__ == "__main__":
    app.run(host="0.0.0.0", port=5000)
```

**Reading the app.** `load_devices()` reads `devices.txt` and skips blank lines.
`find_duplicates()` counts how many times each IP appears and returns the ones seen more
than once. The `/` route shows an HTML page with PASS or FAIL and a table of devices. The
`/check` route returns the same result as JSON, which a script or pipeline can read.
`host="0.0.0.0"` makes Flask listen on every interface inside the container. With the
default (`127.0.0.1`), the app would only answer requests from inside the container, and
the published port would not reach it. Flask's built-in server is fine for a lab; it is
not meant for production.

**`requirements.txt`**
```
Flask==3.1.3
Werkzeug==3.1.9
```
Pinning exact versions means every build installs the same, known-good libraries.

**`Dockerfile`** (name it exactly `Dockerfile`, with no extension)
```dockerfile
FROM python:3.13-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY app.py devices.txt ./
EXPOSE 5000
CMD ["python", "app.py"]
```

**Reading the Dockerfile.** `FROM` starts from a small official Python image. `WORKDIR`
sets the folder the remaining steps run in. `COPY` and `RUN pip install` add the
dependencies, the second `COPY` adds the app and its data, `EXPOSE` documents the port the
app listens on, and `CMD` is the command the container runs when it starts.

> **Why copy requirements.txt first?** Docker caches each step as a layer. Installing the
> dependencies before copying the app code means that editing `app.py` or `devices.txt`
> does not repeat the install on the next build.

### Part 5: Build and run your image
1. Build the image. The dot at the end is the build context (the current folder):
   ```bash
   docker build -t ip-checker .
   ```
2. Run it, publishing container port 5000 on host port 5000:
   ```bash
   docker run -d -p 5000:5000 --name ip-checker ip-checker
   ```
3. Open <http://localhost:5000>. The page reports **PASS - all device IPs are unique**. You
   can also test from the terminal:
   ```bash
   curl http://localhost:5000
   curl http://localhost:5000/check     # JSON: {"duplicates": [], "ok": true}
   docker logs ip-checker
   ```
   In Windows PowerShell, type `curl.exe` instead of `curl`. There, `curl` is an alias for
   `Invoke-WebRequest`, which prints a different format. Git Bash, macOS, and Linux use
   `curl` as shown.

### Part 6: Watch the checker catch a duplicate
1. Edit `devices.txt`: change `sw1 10.0.0.3` to `sw1 10.0.0.1` (the same IP as r1) and save.
2. Rebuild the image and replace the container. The image holds a copy of `devices.txt`,
   so the container does not see your edit until you rebuild:
   ```bash
   docker build -t ip-checker .
   docker rm -f ip-checker
   docker run -d -p 5000:5000 --name ip-checker ip-checker
   ```
3. Refresh <http://localhost:5000>. The page shows **FAIL - duplicate IP(s): 10.0.0.1** in
   red, and `/check` returns `{"duplicates": ["10.0.0.1"], "ok": false}`.
4. Change the IP back to `10.0.0.3`, rebuild, and run the container again. The page returns
   to PASS. The rebuild is fast because Docker reused the cached dependency layer.

### Part 7: Publish to Docker Hub
1. Create a free account at <https://hub.docker.com> and verify your email.
2. Create an access token. Sign in at <https://app.docker.com>, click your avatar, and open
   **Account settings → Personal access tokens → Generate new token**. Name it
   `CNIT 381 lab` and change **Access permissions** to **Repo Read & Write** (the default,
   read-only, cannot push). Copy the token now; Docker Hub shows it only once.
3. Log in from the terminal (replace `yourusername`). At the password prompt, paste the
   access token:
   ```bash
   docker login -u yourusername
   ```
4. Tag the image for your Docker Hub namespace and push it:
   ```bash
   docker tag ip-checker yourusername/ip-checker:v1.0
   docker push yourusername/ip-checker:v1.0
   ```
5. On hub.docker.com, open **Repositories**. You should see `ip-checker` with the `v1.0` tag.

> **Protect the token.** The password for `docker login` is the access token, not your
> account password. Treat it like a password: never commit it to Git and never show it in a
> screenshot. If it leaks, delete it on Docker Hub and generate a new one.

**Screenshot 1:** your image on Docker Hub, showing `yourusername/ip-checker` with the
`v1.0` tag.

### Part 8: Pull and test from Docker Hub
Remove your local copies, then pull the image back from Docker Hub and run it:
```bash
docker rm -f ip-checker
docker rmi ip-checker yourusername/ip-checker:v1.0

docker pull yourusername/ip-checker:v1.0
docker run -d -p 5001:5000 --name test-from-hub yourusername/ip-checker:v1.0
curl http://localhost:5001

docker rm -f test-from-hub          # clean up
```
The tool answers on port 5001, so the image you pulled from Docker Hub runs the same as the
one you built. Host port 5001 maps to the same container port, 5000; only the host side
changed.

### Part 9: Update your weekly README
1. Go back to the repository root and open `README.md`:
   ```bash
   cd ~/cnit381/CNIT-381
   code README.md
   ```
2. Add this week's entry and save:
   ```markdown
   ## Week 2
   Containerized a duplicate-IP checker with Docker and published the image to Docker Hub.
   ```
3. Commit and push everything, including the `docker-practice` folder:
   ```bash
   git add .
   git commit -m "Add Week 2 Docker project"
   git push
   ```

**Screenshot 2:** your CNIT-381 repository page on GitHub, showing the `docker-practice`
folder and the updated README with the Week 2 entry.

## Verify
- `docker run hello-world` prints `Hello from Docker!`.
- <http://localhost:5000> shows PASS with the sample devices, and `curl http://localhost:5000/check`
  returns `{"duplicates": [], "ok": true}`.
- With `sw1` set to `10.0.0.1`, the page shows `FAIL - duplicate IP(s): 10.0.0.1`.
- `yourusername/ip-checker:v1.0` appears on Docker Hub, and the pulled copy answers on
  <http://localhost:5001>.

## Command reference

**Containers**
- `docker run` — create and start a container (`-d` background, `-p host:container` ports, `--name name`).
- `docker ps` — list running containers (`-a` for all).
- `docker logs <name>` — show a container's output.
- `docker exec -it <name> bash` — open a shell in a running container.
- `docker stop` / `docker start <name>` — stop or start a container.
- `docker rm <name>` — remove a container (`-f` removes a running one).

**Images**
- `docker build -t <name> .` — build an image from the Dockerfile in the current folder.
- `docker images` — list local images.
- `docker tag <image> <user>/<image>:<tag>` — tag an image for a registry.
- `docker push` / `docker pull` — upload an image to, or download it from, a registry.
- `docker rmi <name>` — remove an image.

## Troubleshooting
- **"Cannot connect to the Docker daemon."** Docker Desktop is not running. Start it and
  wait for the whale icon to settle.
- **"Port is already allocated."** Another container is using that host port. Run
  `docker ps` and stop it, or use a different host port, for example `-p 5002:5000`.
  On macOS, the AirPlay Receiver uses port 5000; use `-p 5002:5000` or turn AirPlay
  Receiver off in System Settings.
- **"The container name is already in use."** Remove the old one with
  `docker rm -f <name>`, or choose a different `--name`.
- **The page still shows the old result after you edit devices.txt.** Rebuild the image and
  replace the container (Part 6, step 2).
- **`docker login` fails, or `docker push` is denied.** Use the access token as the
  password, not your account password, and make sure the token has **Repo Read & Write**
  permission. In the terminal, paste with Ctrl+Shift+V.

## Submit
Submit two screenshots to the CNIT 381 Week 2 labs dropbox:
1. Your image on Docker Hub, `yourusername/ip-checker:v1.0` (objective 5).
2. Your CNIT-381 GitHub page showing the `docker-practice` folder and the README with the
   Week 2 entry (objective 3).

Objectives 1, 2, and 4 are checked as you work: the hello-world message, the nginx page,
and the PASS and FAIL results in Parts 5 and 6.
