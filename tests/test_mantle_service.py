"""Exercise deployment lifecycle decisions without accessing a Docker daemon."""

import json
import os
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="The deployment service uses POSIX shell tools.",
)
MANTLE = Path(__file__).resolve().parents[1] / "docker/mantle"
IMAGE_ID = "sha256:" + "c" * 64
VERSION = "20261201"
TEMPLATE_BASE = "/mnt/new_data/web_apps/nzgd_map"


@pytest.fixture
def base(tmp_path: Path) -> Path:
    """A base folder as the server has it: a version of the data and a link."""
    base = (tmp_path / "base").resolve()
    version = base / "data" / VERSION
    version.mkdir(parents=True)
    for name in ("curated.db", "site_context.db", "vs30_estimates.db"):
        (version / name).touch()
    (base / "data" / "current").symlink_to(VERSION)
    (base / "data" / "geoNet_stats+2023-06-28.ll").touch()
    return base


@pytest.fixture
def release(tmp_path: Path, base: Path) -> Path:
    """A release folder with a copy of the helper and a deployment.env."""
    release = base / "releases" / "20261201"
    release.mkdir(parents=True)
    shutil.copy(MANTLE / "container-service.sh", release)
    text = (MANTLE / "release-template/deployment.env").read_text()
    for name, value in {
        "@RELEASE_ID@": "20261201",
        "@IMAGE_ID@": IMAGE_ID,
        "@PREVIOUS_RELEASE_ID@": "20261006",
        "@PREVIOUS_IMAGE_ID@": "sha256:" + "d" * 64,
        "@PREVIOUS_BASE@": str(base),
        TEMPLATE_BASE: str(base),
    }.items():
        text = text.replace(name, value)
    (release / "deployment.env").write_text(text)
    return release


@pytest.fixture
def service_stub(tmp_path: Path, release: Path):
    executable = tmp_path / "docker"
    executable.write_text(
        """#!/usr/bin/env python3
import json
import os
import sys
from pathlib import Path

path = Path(os.environ['NZGD_MANTLE_TEST_STATE'])
state = json.loads(path.read_text())
args = sys.argv[1:]
assert args[:2] == ['--host', 'unix:///run/user/1010/docker.sock']
args = args[2:]
state['calls'].append(args)
result = 0
if args[0] == 'info':
    if state.get('daemon_delays', 0):
        state['daemon_delays'] -= 1
        result = 1
elif args[:2] == ['image', 'inspect']:
    print(state['image'])
elif args[:2] == ['container', 'inspect']:
    if 'Labels' in args[3]:
        if state['owner'] is None:
            result = 1
        else:
            print(state['owner'])
    else:
        health = state['health'].pop(0)
        if health is None:
            # The container runs with --rm: once it has ended, it is gone.
            print('Error: No such container: nzgd_map.service', file=sys.stderr)
            result = 1
        else:
            print(health)
elif args[:2] == ['container', 'rm']:
    state['owner'] = None
elif args[0] in ['run', 'stop']:
    pass
else:
    raise AssertionError(args)
path.write_text(json.dumps(state))
sys.exit(result)
"""
    )
    executable.chmod(0o755)
    sleeper = tmp_path / "sleep"
    sleeper.write_text("#!/bin/sh\nexit 0\n")
    sleeper.chmod(0o755)
    state_path = tmp_path / "state.json"

    def invoke(action: str, mainpid: int | None = None, **overrides):
        state = {
            "calls": [],
            "image": IMAGE_ID,
            "owner": None,
            "health": ["running healthy"],
            **overrides,
        }
        state_path.write_text(json.dumps(state))
        environment = {
            **{name: value for name, value in os.environ.items() if name != "MAINPID"},
            "PATH": str(tmp_path) + os.pathsep + os.environ["PATH"],
            "NZGD_MANTLE_TEST_STATE": str(state_path),
        }
        # systemd gives ExecStartPost the process id of the docker run.
        if mainpid is not None:
            environment["MAINPID"] = str(mainpid)
        result = subprocess.run(
            ["bash", str(release / "container-service.sh"), action],
            env=environment,
            capture_output=True,
            text=True,
            timeout=10,
            check=False,
        )
        return result, json.loads(state_path.read_text())

    return invoke


def test_delayed_docker_is_retried(service_stub: Callable):
    result, state = service_stub("prepare", daemon_delays=2)
    assert result.returncode == 0, result.stderr
    assert len([call for call in state["calls"] if call[0] == "info"]) == 3


def test_wrong_image_does_not_remove_any_container(service_stub: Callable):
    result, state = service_stub(
        "prepare", image="sha256:wrong", owner="nzgd_map.service"
    )
    assert result.returncode != 0
    assert state["owner"] == "nzgd_map.service"
    assert not any(call[:2] == ["container", "rm"] for call in state["calls"])


@pytest.mark.parametrize("action", ["prepare", "cleanup", "stop"])
def test_name_collision_is_left_untouched(service_stub: Callable, action: str):
    result, state = service_stub(action, owner="another-service")
    assert result.returncode != 0
    assert state["owner"] == "another-service"
    assert not any(
        call[0] == "stop" or call[:2] == ["container", "rm"] for call in state["calls"]
    )


def test_previous_owned_container_is_cleaned_before_start(service_stub: Callable):
    result, state = service_stub("prepare", owner="nzgd_map.service")
    assert result.returncode == 0, result.stderr
    assert state["owner"] is None


def test_run_uses_pinned_image_read_only_mounts_and_private_key_file(
    service_stub: Callable, base: Path
):
    result, state = service_stub("run")
    assert result.returncode == 0, result.stderr
    (command,) = state["calls"]
    assert command[-1] == IMAGE_ID
    assert command[command.index("--pull") + 1] == "never"
    assert command[command.index("--publish") + 1] == "7777:80"
    assert command[command.index("--env-file") + 1] == str(
        base / "runtime/container.env"
    )
    assert "GEOTECH_DATA_DIR=/data" in command
    assert not any("nzgd.db" in part for part in command)
    mounts = [command[i + 1] for i, part in enumerate(command) if part == "--mount"]
    assert len(mounts) == 3
    assert all(mount.endswith(",readonly") for mount in mounts)
    # The container gets the folder that the link names, not the link.
    assert f"type=bind,source={base / 'data' / VERSION},target=/data,readonly" in mounts
    assert (
        f"type=bind,source={base / 'data/geoNet_stats+2023-06-28.ll'},"
        "target=/stations/geonet.ll,readonly"
    ) in mounts
    assert any(
        "target=/usr/local/var/geotech_data_explorer-instance/config.py," in mount
        for mount in mounts
    )


@pytest.mark.parametrize("action", ["prepare", "run"])
@pytest.mark.parametrize("fault", ["missing", "link to nothing", "link to a file"])
def test_a_data_link_that_names_no_folder_stops_prepare_and_run(
    service_stub: Callable, base: Path, action: str, fault: str
):
    link = base / "data/current"
    link.unlink()
    if fault == "link to nothing":
        link.symlink_to("no-such-version")
    elif fault == "link to a file":
        link.symlink_to("geoNet_stats+2023-06-28.ll")
    result, state = service_stub(action)
    assert result.returncode != 0
    assert "The data folder that data/current names is missing." in result.stderr
    assert not any(
        call[0] in ("run", "stop") or call[:2] == ["container", "rm"]
        for call in state["calls"]
    )


def test_an_empty_base_stops_every_action(service_stub: Callable, release: Path):
    path = release / "deployment.env"
    lines = path.read_text().splitlines()
    path.write_text(
        "\n".join(
            "NZGD_MAP_BASE=" if line.startswith("NZGD_MAP_BASE=") else line
            for line in lines
        )
    )
    result, state = service_stub("run")
    assert result.returncode != 0
    assert "NZGD_MAP_BASE" in result.stderr
    assert state["calls"] == []


def test_health_waits_for_a_successful_application_check(service_stub: Callable):
    # Without MAINPID, a container that is not there yet is waited for.
    result, state = service_stub(
        "healthy", health=[None, "", "running starting", "running healthy"]
    )
    assert result.returncode == 0, result.stderr
    assert state["health"] == []


def ended_process() -> int:
    """The id of a process that the test started, and that has ended."""
    process = subprocess.Popen(["true"])
    process.wait()
    return process.pid


def test_an_app_that_stopped_while_starting_fails_at_once(service_stub: Callable):
    # The docker run that systemd started has ended, and its container is gone.
    result, state = service_stub(
        "healthy", mainpid=ended_process(), health=[None, "running healthy"]
    )
    assert result.returncode != 0
    assert result.stderr == (
        "The app stopped while it was starting; its own lines above say why.\n"
    )
    assert state["health"] == ["running healthy"]


@pytest.mark.parametrize("whose", ["its own", "another account's"])
def test_a_docker_run_that_runs_is_waited_for(service_stub: Callable, whose: str):
    # Process 1 is root's: kill -0 answers "not permitted", which is not "gone".
    mainpid = os.getpid() if whose == "its own" else 1
    result, state = service_stub(
        "healthy",
        mainpid=mainpid,
        health=[None, "running starting", "running healthy"],
    )
    assert result.returncode == 0, result.stderr
    assert state["health"] == []


@pytest.mark.parametrize(
    "health", ["running unhealthy", "exited unhealthy", "dead starting"]
)
def test_failed_application_health_fails_startup(service_stub: Callable, health: str):
    result, _ = service_stub("healthy", health=[health])
    assert result.returncode != 0
    assert "failed" in result.stderr


def test_stop_only_stops_the_labeled_application(service_stub: Callable):
    result, state = service_stub("stop", owner="nzgd_map.service")
    assert result.returncode == 0, result.stderr
    assert state["calls"][-1] == ["stop", "--time", "30", "nzgd_map.service"]
