"""Executable lab test for the network config pipeline.

Offline: runs the generator on the sample intent, checks the rendered config, checks that
validation rejects duplicate and invalid IPs, and checks the Dockerfile and workflow are
consistent with the lab files. Optional (RUN_DOCKER=1): builds and runs the image.
"""
import ast, importlib.util, os, pathlib, shutil, subprocess, sys
import pytest, yaml

LABS = pathlib.Path(__file__).resolve().parents[1] / "labs"
GENERATE = LABS / "generate.py"
LAB_FILES = ["generate.py", "template.j2", "devices.yml", "requirements.txt"]

EXPECTED_R1 = """hostname r1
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
"""


def _load():
    pytest.importorskip("jinja2")
    spec = importlib.util.spec_from_file_location("cicd_generate", GENERATE)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def workdir(tmp_path):
    """A copy of the lab folder, so the generator writes configs/ outside the repo."""
    for name in LAB_FILES:
        shutil.copy(LABS / name, tmp_path / name)
    return tmp_path


def _run(cwd):
    return subprocess.run([sys.executable, "generate.py"], cwd=cwd,
                          capture_output=True, text=True)


def test_generator_parses():
    ast.parse(GENERATE.read_text())


def test_intent_is_valid_yaml():
    data = yaml.safe_load((LABS / "devices.yml").read_text())
    assert [d["name"] for d in data["devices"]] == ["r1", "sw1"]


def test_generates_expected_configs(workdir):
    pytest.importorskip("jinja2")
    r = _run(workdir)
    assert r.returncode == 0, r.stdout + r.stderr
    assert "OK - generated 2 device config(s)" in r.stdout
    assert (workdir / "configs" / "r1.cfg").read_text() == EXPECTED_R1
    sw1 = (workdir / "configs" / "sw1.cfg").read_text()
    assert "hostname sw1" in sw1 and "ip address 192.168.10.2 255.255.255.0" in sw1


def test_duplicate_ip_fails_the_run(workdir):
    pytest.importorskip("jinja2")
    intent = workdir / "devices.yml"
    intent.write_text(intent.read_text().replace("192.168.10.2", "192.168.10.1"))
    r = _run(workdir)
    assert r.returncode == 1
    assert "VALIDATION FAILED:" in r.stdout
    assert "duplicate IP 192.168.10.1 on sw1 Vlan10 and r1 GigabitEthernet0/0" in r.stdout
    assert not (workdir / "configs").exists()


def test_invalid_ip_is_reported():
    devices = [{"name": "r1", "interfaces": [{"name": "Gi0/0", "ip": "192.168.10.300"}]}]
    assert _load().validate(devices) == ["r1 Gi0/0: invalid IP 192.168.10.300"]


def test_dockerfile_copies_existing_files():
    for line in (LABS / "Dockerfile").read_text().splitlines():
        if line.startswith("COPY"):
            for src in line.split()[1:-1]:
                assert (LABS / src).exists(), f"Dockerfile copies missing file {src}"


def test_workflow_runs_generator_and_uploads_configs():
    wf = yaml.safe_load((LABS / "config-ci.yml").read_text())
    steps = wf["jobs"]["generate"]["steps"]
    runs = " ".join(s.get("run", "") for s in steps)
    assert "generate.py" in runs and "requirements.txt" in runs
    upload = [s for s in steps if str(s.get("uses", "")).startswith("actions/upload-artifact")]
    assert upload and upload[0]["with"]["name"] == "device-configs"


@pytest.mark.parametrize("name", LAB_FILES + ["Dockerfile", "config-ci.yml"])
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
        assert "sk-ant-" not in text and "AKIA" not in text, p.name  # security gate


def test_docker_build_and_run():
    if os.environ.get("RUN_DOCKER") != "1":
        pytest.skip("set RUN_DOCKER=1 to build and run the image")
    tag = "cnit381-config-pipeline-test"
    subprocess.run(["docker", "build", "-t", tag, str(LABS)], check=True)
    r = subprocess.run(["docker", "run", "--rm", tag], capture_output=True, text=True, check=True)
    assert "OK - generated 2 device config(s)" in r.stdout
