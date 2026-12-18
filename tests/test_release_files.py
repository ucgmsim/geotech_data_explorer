"""Write the files of a release from its ids, and check systemd accepts the unit."""

import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="The release scripts use POSIX shell tools.",
)
MANTLE = Path(__file__).resolve().parents[1] / "docker/mantle"
BASE = "/mnt/new_data/web_apps/nzgd_map"
RELEASE_ID = "20261201"
IMAGE_ID = "sha256:" + "a" * 64
PREVIOUS_RELEASE_ID = "20261006"
PREVIOUS_IMAGE_ID = "sha256:" + "b" * 64
IDS = [RELEASE_ID, IMAGE_ID, PREVIOUS_RELEASE_ID, PREVIOUS_IMAGE_ID]


@pytest.fixture
def mantle(tmp_path: Path) -> Path:
    """A copy of the script and the template, as in a checkout."""
    folder = tmp_path / "repo/docker/mantle"
    folder.mkdir(parents=True)
    shutil.copy(MANTLE / "make-release-files.sh", folder)
    shutil.copytree(MANTLE / "release-template", folder / "release-template")
    return folder


def make(mantle: Path, *arguments: str, cwd: Path | None = None):
    return subprocess.run(
        ["bash", str(mantle / "make-release-files.sh"), *arguments],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        cwd=cwd,
    )


def env_of(path: Path) -> dict[str, str]:
    return dict(
        line.split("=", 1)
        for line in path.read_text().splitlines()
        if line and not line.startswith("#")
    )


def test_the_files_of_a_release_are_written(mantle: Path, tmp_path: Path):
    result = make(mantle, *IDS, cwd=tmp_path)
    assert result.returncode == 0, result.stderr
    assert result.stdout.splitlines()[-1] == (
        "done: wrote docker/mantle/releases/20261201; read both files, then commit them"
    )
    folder = mantle / "releases" / RELEASE_ID
    assert sorted(path.name for path in folder.iterdir()) == [
        "deployment.env",
        "nzgd_map.service",
    ]
    env = env_of(folder / "deployment.env")
    assert list(env) == [
        "NZGD_MAP_RELEASE_ID",
        "NZGD_MAP_IMAGE_ID",
        "NZGD_MAP_PREVIOUS_RELEASE_ID",
        "NZGD_MAP_PREVIOUS_IMAGE_ID",
        "NZGD_MAP_BASE",
        "NZGD_MAP_PREVIOUS_BASE",
        "NZGD_MAP_STATIONS_NAME",
        "NZGD_MAP_BOT_FOLDER",
        "NZGD_MAP_BOT_GEX",
        "NZGD_MAP_BOT_TOML",
        "NZGD_MAP_BOT_GROUP",
    ]
    assert env["NZGD_MAP_RELEASE_ID"] == RELEASE_ID
    assert env["NZGD_MAP_IMAGE_ID"] == IMAGE_ID
    assert env["NZGD_MAP_PREVIOUS_RELEASE_ID"] == PREVIOUS_RELEASE_ID
    assert env["NZGD_MAP_PREVIOUS_IMAGE_ID"] == PREVIOUS_IMAGE_ID
    assert env["NZGD_MAP_BASE"] == BASE
    assert env["NZGD_MAP_PREVIOUS_BASE"] == BASE
    unit = (folder / "nzgd_map.service").read_text()
    execs = [line for line in unit.splitlines() if line.startswith("Exec")]
    assert len(execs) == 5
    assert all(f"{BASE}/releases/{RELEASE_ID}/container-service.sh" in x for x in execs)
    assert f"RequiresMountsFor={BASE}" in unit
    assert "zfs-mount.service" in unit
    for path in folder.iterdir():
        assert not re.search(r"@[A-Z_]+@", path.read_text()), path.name


def test_a_previous_base_is_written_as_given(mantle: Path):
    previous = "/mnt/mantle_data/nzgd_map"
    result = make(mantle, *IDS, previous)
    assert result.returncode == 0, result.stderr
    env = env_of(mantle / "releases" / RELEASE_ID / "deployment.env")
    assert env["NZGD_MAP_PREVIOUS_BASE"] == previous
    assert env["NZGD_MAP_BASE"] == BASE


@pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="systemd-analyze is not here"
)
def test_systemd_accepts_the_unit(mantle: Path, tmp_path: Path):
    assert make(mantle, *IDS).returncode == 0
    unit = (mantle / "releases" / RELEASE_ID / "nzgd_map.service").read_text()
    # The helper does not exist at the server's paths on this computer, so the
    # copy of the unit points at a real executable under tmp_path.
    base = tmp_path / "base"
    helper = base / "releases" / RELEASE_ID / "container-service.sh"
    helper.parent.mkdir(parents=True)
    helper.write_text("#!/bin/sh\n")
    helper.chmod(0o755)
    path = tmp_path / "nzgd_map.service"
    path.write_text(unit.replace(BASE, str(base)))
    result = subprocess.run(
        ["systemd-analyze", "verify", str(path)],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    # systemd-analyze gives status 0 even for a line it ignores, and says so in
    # words; a clean unit gives no words at all.
    assert result.stdout + result.stderr == ""


def settings_of(path: Path) -> list[str]:
    """The lines of a unit file, without its comments and empty lines."""
    lines = [line.strip() for line in path.read_text().splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def test_the_units_of_automatic_updates_are_the_same_in_every_release():
    assert settings_of(MANTLE / "nzgd_map-auto-update.service") == [
        "[Unit]",
        "Description=Put a new version of the data bot on the NZGD site, if there is one",
        "RequiresMountsFor=/mnt/new_data",
        "After=nzgd_map.service",
        "[Service]",
        "Type=oneshot",
        f"ExecStart={BASE}/auto-update run",
        "TimeoutStartSec=2h",
        "TimeoutStopSec=15min",
    ]
    assert settings_of(MANTLE / "nzgd_map-auto-update.timer") == [
        "[Unit]",
        "Description=Look each hour for a new version of the data bot for the NZGD site",
        "[Timer]",
        "OnCalendar=hourly",
        "RandomizedDelaySec=10min",
        "Unit=nzgd_map-auto-update.service",
        "[Install]",
        "WantedBy=timers.target",
    ]
    for name in ["nzgd_map-auto-update.service", "nzgd_map-auto-update.timer"]:
        assert not re.search(r"@[A-Z_]+@", (MANTLE / name).read_text()), name


@pytest.mark.skipif(
    shutil.which("systemd-analyze") is None, reason="systemd-analyze is not here"
)
def test_systemd_accepts_the_units_of_automatic_updates(tmp_path: Path):
    # The link that the service runs is not at the server's path on this
    # computer: the copy of the service points at a real executable instead.
    base = tmp_path / "base"
    base.mkdir()
    (base / "auto-update").write_text("#!/bin/sh\n")
    (base / "auto-update").chmod(0o755)
    folder = tmp_path / "release"
    folder.mkdir()
    paths = []
    for name in ["nzgd_map-auto-update.service", "nzgd_map-auto-update.timer"]:
        text = (MANTLE / name).read_text().replace(BASE, str(base))
        (folder / name).write_text(text)
        paths.append(str(folder / name))
    result = subprocess.run(
        ["systemd-analyze", "verify", *paths],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    said = result.stdout + result.stderr
    assert result.returncode == 0, said
    # This computer's own units may draw words from systemd-analyze: only a
    # line that names one of the two units is a fault of theirs.
    names = ["nzgd_map-auto-update.service", "nzgd_map-auto-update.timer"]
    assert [line for line in said.splitlines() if any(n in line for n in names)] == []


@pytest.mark.parametrize(
    "arguments",
    [
        ["2026120", IMAGE_ID, PREVIOUS_RELEASE_ID, PREVIOUS_IMAGE_ID],
        [RELEASE_ID, "sha256:abc", PREVIOUS_RELEASE_ID, PREVIOUS_IMAGE_ID],
        [RELEASE_ID, IMAGE_ID, "x" * 8, PREVIOUS_IMAGE_ID],
        [RELEASE_ID, IMAGE_ID, PREVIOUS_RELEASE_ID, "sha256:" + "G" * 64],
        [RELEASE_ID, IMAGE_ID, RELEASE_ID, PREVIOUS_IMAGE_ID],
        [RELEASE_ID, IMAGE_ID, PREVIOUS_RELEASE_ID, IMAGE_ID],
        [*IDS, "relative/path"],
        [*IDS, "/path with a space"],
    ],
)
def test_bad_ids_are_refused(mantle: Path, arguments: list[str]):
    result = make(mantle, *arguments)
    assert result.returncode == 1
    assert result.stderr.startswith("refused: ")
    assert len(result.stderr.strip().splitlines()) == 1
    assert not (mantle / "releases").exists() or not list(
        (mantle / "releases").iterdir()
    )


def test_a_folder_that_is_there_is_refused(mantle: Path):
    folder = mantle / "releases" / RELEASE_ID
    folder.mkdir(parents=True)
    (folder / "deployment.env").write_text("kept\n")
    result = make(mantle, *IDS)
    assert result.returncode == 1
    assert result.stderr.startswith("refused: ")
    assert (folder / "deployment.env").read_text() == "kept\n"
    assert [path.name for path in folder.parent.iterdir()] == [RELEASE_ID]


@pytest.mark.parametrize(
    "previous",
    ["/x;hostname", "/x&y", "/x|y", "/x>y", "/x#y", "/x$y", "/x\ny", "/x'y", "/x y"],
)
def test_a_previous_base_with_a_character_bash_would_act_on_is_refused(
    mantle: Path, previous: str
):
    result = make(mantle, *IDS, previous)
    assert result.returncode == 1
    assert result.stderr == (
        "refused: the previous base must be an absolute path of letters, digits "
        "and . _ / + - only.\n"
    )
    assert not (mantle / "releases").exists()


def test_a_previous_base_with_an_accented_letter_is_refused_in_any_locale(
    mantle: Path,
):
    # In such a locale [A-Za-z] can match an accented letter.
    result = subprocess.run(
        ["bash", str(mantle / "make-release-files.sh"), *IDS, "/mnt/caf\u00e9"],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
        env={**os.environ, "LC_ALL": "en_US.UTF-8"},
    )
    assert result.returncode == 1
    assert result.stderr.endswith(
        "refused: the previous base must be an absolute path of letters, digits "
        "and . _ / + - only.\n"
    )
    assert not (mantle / "releases").exists()


def test_the_written_env_file_reads_back_as_given(mantle: Path):
    previous = "/mnt/old_data/nzgd-map+1.x"
    assert make(mantle, *IDS, previous).returncode == 0
    folder = mantle / "releases" / RELEASE_ID
    names = list(env_of(folder / "deployment.env"))
    script = 'source "$1"; for n in "${@:2}"; do printf "%s\\n" "${!n}"; done'
    result = subprocess.run(
        ["bash", "-c", script, "bash", str(folder / "deployment.env"), *names],
        capture_output=True,
        text=True,
        check=True,
    )
    assert result.stdout.splitlines() == [
        RELEASE_ID,
        IMAGE_ID,
        PREVIOUS_RELEASE_ID,
        PREVIOUS_IMAGE_ID,
        BASE,
        previous,
        "geoNet_stats+2023-06-28.ll",
        "/mnt/new_data/geotech_bot",
        "/mnt/new_data/geotech_bot/code/geotech_extract/.venv/bin/gex",
        "/mnt/new_data/geotech_bot/bot.toml",
        "geotech",
    ]


def test_the_written_folder_and_files_have_the_modes_to_copy(mantle: Path):
    assert make(mantle, *IDS).returncode == 0
    folder = mantle / "releases" / RELEASE_ID
    assert folder.stat().st_mode & 0o777 == 0o755
    for path in folder.iterdir():
        assert path.stat().st_mode & 0o777 == 0o644, path.name
