"""Verify that the container supervisor stops both servers on failure or shutdown."""

import os
import shutil
import signal
import subprocess
import time
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="The deployment supervisor requires a POSIX system and bash.",
)
ROOT = Path(__file__).resolve().parents[1]
START_SCRIPT = ROOT / "docker/start.sh"
DOCKERFILE = ROOT / "docker/Dockerfile"
DOCKERIGNORE = ROOT / ".dockerignore"


@pytest.fixture
def server_environment(tmp_path: Path) -> dict[str, str]:
    stub = """#!/usr/bin/env python3
import os
import signal
import sys
import time
from pathlib import Path
name = Path(sys.argv[0]).name
directory = Path(os.environ['NZGD_SUPERVISOR_TEST_DIR'])
signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
(directory / (name + '.pid')).write_text(str(os.getpid()))
if name == os.environ.get('NZGD_SUPERVISOR_TEST_FAIL'):
    other = directory / (('nginx' if name == 'uwsgi' else 'uwsgi') + '.pid')
    deadline = time.monotonic() + 5
    while not other.exists() and time.monotonic() < deadline:
        time.sleep(0.01)
    sys.exit(int(os.environ.get('NZGD_SUPERVISOR_TEST_CODE', '7')))
signal.pause()
"""
    for name in ["nginx", "uwsgi"]:
        executable = tmp_path / name
        executable.write_text(stub)
        executable.chmod(0o755)
    data_folder = tmp_path / "data"
    data_folder.mkdir()
    return {
        **os.environ,
        "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
        "SECRET_KEY": "local-supervisor-test-only",
        "GEOTECH_DATA_DIR": str(data_folder),
        "NZGD_SUPERVISOR_TEST_DIR": str(tmp_path),
    }


def _wait_for_servers(tmp_path: Path):
    deadline = time.monotonic() + 5
    while not all((tmp_path / f"{name}.pid").exists() for name in ["nginx", "uwsgi"]):
        if time.monotonic() >= deadline:
            pytest.fail("The fake servers did not start")
        time.sleep(0.01)


def _assert_servers_stopped(tmp_path: Path):
    for name in ["nginx", "uwsgi"]:
        pid = int((tmp_path / f"{name}.pid").read_text())
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)


@pytest.mark.parametrize("server, code", [("uwsgi", 7), ("nginx", 9), ("nginx", 0)])
def test_server_exit_stops_container_and_other_server(
    server_environment: dict[str, str], tmp_path: Path, server: str, code: int
):
    server_environment.update(
        NZGD_SUPERVISOR_TEST_FAIL=server, NZGD_SUPERVISOR_TEST_CODE=str(code)
    )
    process = subprocess.Popen(
        ["bash", str(START_SCRIPT)],
        env=server_environment,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        start_new_session=True,
    )
    try:
        stdout, stderr = process.communicate(timeout=10)
        assert process.returncode == (code or 1), (stdout, stderr)
        _assert_servers_stopped(tmp_path)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


def test_container_termination_stops_both_servers(
    server_environment: dict[str, str], tmp_path: Path
):
    process = subprocess.Popen(
        ["bash", str(START_SCRIPT)], env=server_environment, start_new_session=True
    )
    try:
        _wait_for_servers(tmp_path)
        process.terminate()
        assert process.wait(timeout=10) == 143
        _assert_servers_stopped(tmp_path)
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait()


@pytest.mark.parametrize("kind", ["missing", "a file"])
def test_an_unreadable_data_folder_stops_the_start(
    server_environment: dict[str, str], tmp_path: Path, kind: str
):
    not_a_folder = tmp_path / "no_such_folder"
    if kind == "a file":
        not_a_folder.write_text("a file stands where the folder should be")
    server_environment["GEOTECH_DATA_DIR"] = str(not_a_folder)
    done = subprocess.run(
        ["bash", str(START_SCRIPT)],
        env=server_environment,
        capture_output=True,
        text=True,
        timeout=10,
        check=False,
    )
    assert done.returncode == 1
    assert done.stderr == (
        f"The configured data folder is not readable: {not_a_folder}\n"
    )
    assert not (tmp_path / "nginx.pid").exists()
    assert not (tmp_path / "uwsgi.pid").exists()


def test_the_image_asks_the_health_address():
    dockerfile = DOCKERFILE.read_text()
    health_check = [line for line in dockerfile.splitlines() if "urlopen(" in line]
    assert len(health_check) == 1
    assert "http://127.0.0.1/nzgd/health" in health_check[0]
    assert "!= 200" in health_check[0]
    assert "NZGD_DATABASE_PATH" not in dockerfile


def _copied_from_the_repository() -> list[str]:
    """Give the sources of the COPY lines of the Dockerfile that copy from the
    build folder (not those that copy from another stage)."""
    sources = []
    for line in DOCKERFILE.read_text().splitlines():
        words = line.split()
        if not words or words[0] != "COPY":
            continue
        arguments = [word for word in words[1:] if not word.startswith("--")]
        if any(word.startswith("--from=") for word in words[1:]):
            continue
        sources.extend(arguments[:-1])
    return sources


def test_the_dockerignore_lets_in_everything_the_dockerfile_copies():
    sources = _copied_from_the_repository()
    assert "LICENSE" in sources
    let_in = {
        line[1:].rstrip("/")
        for line in DOCKERIGNORE.read_text().splitlines()
        if line.startswith("!")
    }
    for source in sources:
        assert (ROOT / source).exists(), source
        assert source.rstrip("/") in let_in, source
