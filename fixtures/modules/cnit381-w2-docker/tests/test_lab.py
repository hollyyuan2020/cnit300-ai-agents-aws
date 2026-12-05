"""Executable lab test for the Docker IP-checker lab.

Offline: loads the Flask app, checks both routes on the sample device list (PASS) and on a
list with a duplicate IP (FAIL), and checks the Dockerfile is consistent with the lab files.
Optional (RUN_DOCKER=1): builds the image, runs it on a free host port, and calls /check.
"""
import ast, importlib.util, json, os, pathlib, shutil, socket, subprocess, time, urllib.request
import pytest

LABS = pathlib.Path(__file__).resolve().parents[1] / "labs"
APP = LABS / "app.py"
LAB_FILES = ["app.py", "devices.txt", "requirements.txt", "Dockerfile"]


def _load():
    pytest.importorskip("flask")
    spec = importlib.util.spec_from_file_location("docker_ip_checker", APP)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def client(tmp_path, monkeypatch):
    """A Flask test client running from a copy of the lab folder (devices.txt is relative)."""
    shutil.copy(LABS / "devices.txt", tmp_path / "devices.txt")
    monkeypatch.chdir(tmp_path)
    return _load().app.test_client(), tmp_path


def test_app_parses():
    ast.parse(APP.read_text())


def test_sample_devices_are_unique():
    mod = _load()
    devices = mod.load_devices(str(LABS / "devices.txt"))
    assert devices == [("r1", "10.0.0.1"), ("r2", "10.0.0.2"), ("sw1", "10.0.0.3")]
    assert mod.find_duplicates(devices) == []


def test_index_and_check_pass(client):
    c, _ = client
    page = c.get("/").get_data(as_text=True)
    assert "PASS - all device IPs are unique" in page
    assert "<td>sw1</td><td>10.0.0.3</td>" in page
    assert c.get("/check").get_json() == {"duplicates": [], "ok": True}


def test_duplicate_ip_is_flagged(client):
    """Part 6: sw1 given r1's IP makes the page and /check report the duplicate."""
    c, folder = client
    f = folder / "devices.txt"
    f.write_text(f.read_text().replace("sw1 10.0.0.3", "sw1 10.0.0.1"))
    assert "FAIL - duplicate IP(s): 10.0.0.1" in c.get("/").get_data(as_text=True)
    assert c.get("/check").get_json() == {"duplicates": ["10.0.0.1"], "ok": False}


def test_blank_lines_are_ignored(tmp_path):
    f = tmp_path / "devices.txt"
    f.write_text("r1 10.0.0.1\n\n  \nr2 10.0.0.2\n")
    assert _load().load_devices(str(f)) == [("r1", "10.0.0.1"), ("r2", "10.0.0.2")]


def test_dockerfile_copies_existing_files_and_exposes_app_port():
    text = (LABS / "Dockerfile").read_text()
    for line in text.splitlines():
        if line.startswith("COPY"):
            for src in line.split()[1:-1]:
                assert (LABS / src).exists(), f"Dockerfile copies missing file {src}"
    assert "EXPOSE 5000" in text and 'port=5000' in APP.read_text()


@pytest.mark.parametrize("name", LAB_FILES)
def test_content_md_matches_lab_files(name):
    """content.md embeds the lab code for students; it must not drift from labs/."""
    content = {l.strip() for l in (LABS.parent / "content.md").read_text(encoding="utf-8").splitlines()}
    for line in (LABS / name).read_text(encoding="utf-8").splitlines():
        if line.strip() and not line.lstrip().startswith("#"):
            assert line.strip() in content, f"{name} line missing from content.md: {line!r}"


def test_no_obvious_secret():
    for p in LABS.iterdir():
        if not p.is_file() or p.suffix == ".pyc":
            continue
        text = p.read_text(encoding="utf-8")
        assert "sk-ant-" not in text and "AKIA" not in text and "dckr_pat_" not in text, p.name


def _free_port():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def test_docker_build_and_run():
    if os.environ.get("RUN_DOCKER") != "1":
        pytest.skip("set RUN_DOCKER=1 to build and run the image")
    tag, name, port = "cnit381-ip-checker-test", "cnit381-ip-checker-test", _free_port()
    subprocess.run(["docker", "build", "-t", tag, str(LABS)], check=True)
    subprocess.run(["docker", "rm", "-f", name], capture_output=True)
    subprocess.run(["docker", "run", "-d", "-p", f"{port}:5000", "--name", name, tag], check=True)
    try:
        body = None
        for _ in range(30):
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/check", timeout=2) as r:
                    body = json.load(r)
                break
            except OSError:
                time.sleep(1)
        assert body == {"duplicates": [], "ok": True}
    finally:
        subprocess.run(["docker", "rm", "-f", name], capture_output=True)
