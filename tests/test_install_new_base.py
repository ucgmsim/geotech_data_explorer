"""Run the installer and the rollback on made-up bases, with stand-ins for the server.

Three situations: the move, where the release that runs is still on the old
base and the new one goes to the new base with its data; a later release on
the new base, over one of the same kind; and a machine where the app does not
run. The whole scripts run, from copies in which the server's fixed paths are
replaced, with the stand-ins of ``tests/stand_ins.py`` on a closed ``PATH``.
"""

import fcntl
import hashlib
import json
import os
import shutil
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

import pytest
from stand_ins import (
    EARLIER,
    EARLIER_BUILD,
    FILES,
    JOURNAL,
    MANTLE,
    NEW,
    NEW_BUILD,
    OLD,
    OLD_BUILD,
    Machine,
    Run,
    links,
    make_version,
    tree,
)

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="The release scripts use POSIX shell tools.",
)
STATIONS = "geoNet_stats+2023-06-28.ll"
OLD_RELEASE = "20261006"
OLD_FILES = MANTLE / "releases" / OLD_RELEASE
OLD_IMAGE = dict(
    line.split("=", 1)
    for line in (OLD_FILES / "deployment.env").read_text().splitlines()
    if "=" in line and not line.startswith("#")
)["NZGD_MAP_IMAGE_ID"]
FIRST, FIRST_IMAGE = "20261218", "sha256:" + "c" * 64
SECOND, SECOND_IMAGE = "20270115", "sha256:" + "f" * 64
UNUSED_IMAGE = "sha256:" + "a" * 64  # an older release's image, still in the store
KEY = "0123456789abcdef" * 4
SECRET = f"SECRET_KEY={KEY}\n"
# Modules that root's python3 would import from the folder it is started in.
PLANTED = ["json", "secrets", "shutil", "sqlite3"]
# The bot's folder is named "databases": its version is named for its build.
SOURCE_VERSION = "build-" + NEW_BUILD.replace(":", "")

EXECUTABLE = ["container-service.sh", "install-public.sh", "rollback-public.sh"]
EXECUTABLE += ["update-data.sh"]
READABLE = ["SHA256SUMS", "config.py", "data-lib.sh", "deployment.env"]
READABLE += ["nzgd_map.service"]

GUARD = "refused: run this with sudo on Mantle"
USAGE = (
    "refused: give --update to replace the running release, "
    "and --data FOLDER to bring data with it"
)
NO_DATA = "refused: there is no data on this base yet: give --data FOLDER"
RUNNING = "refused: the site is running; give --update"
LOCKED = "refused: another update of the data is running"
INTERRUPTED = "refused: interrupted; the site was not touched"
STEP_FAILED = "refused: a step failed (see the lines above); the site was not touched"
UNUSED = "These images are no longer used and may be removed by hand:"
OLDER = "These older folders are no longer used and may be removed by hand:"
RETAINED = "Images, data folders, and the session key have been retained."
ROLLBACK_USAGE = "refused: give no option, or --with-data"
NO_EARLIER = "refused: there is no earlier data to go back to"
SCHEMA_2 = "refused: /data/curated.db has schema version 2; this app reads version 3"


def done(release: str, version: str, build: str) -> str:
    return f"done: release {release} serves {version} (build {build})"


def runs_not(previous: str) -> str:
    return (
        f"refused: the release that runs is not {previous}, or it is not healthy; "
        "look at deployment.env and at nzgd_map.service"
    )


def back(release: str, previous: str) -> str:
    return f"failed: release {release} did not come up; release {previous} serves again"


def not_back(release: str, previous: str) -> str:
    return (
        f"failed: release {release} did not come up, and not release {previous} "
        "either: look at nzgd_map.service"
    )


class Mantle(Machine):
    """An old base and a new base as Mantle has them, a staged release, a source.

    ``runs`` says what runs when the test begins:
    - "old": release 20261006 on the old base (the move is next);
    - "first": release FIRST on the new base, over 20261006 on the old base;
    - "second": release SECOND over FIRST, both on the new base;
    - "nothing": no unit is installed, and nothing runs.
    The staged release is FIRST (over 20261006) where "old" or "nothing" runs,
    and SECOND (over FIRST) otherwise.
    """

    def __init__(self, folder: Path, runs: str) -> None:
        folder = folder.resolve()
        self.new_data = folder / "new_data"
        self.base = self.new_data / "web_apps" / "nzgd_map"
        self.data = self.base / "data"
        self.old = folder / "mantle_data" / "nzgd_map"
        self.unit = folder / "systemd" / "nzgd_map.service"
        self.home = folder / "home" / "nzgd_map"
        self.stage = folder / "staging"
        self.elsewhere = folder / "elsewhere"
        for path in [self.new_data, self.unit.parent, self.home, self.elsewhere]:
            path.mkdir(parents=True)
        # sudo keeps the folder that a command is started from: nothing that
        # lies there may run as root.
        for name in PLANTED:
            (self.elsewhere / f"{name}.py").write_text(
                'open(__file__ + ".imported", "w").close()\n'
            )
        # The bot's folder: other files beside the three, no sums, private.
        self.source = make_version(
            folder / "bot/builds/2026-12-11/workspace/databases", NEW_BUILD
        )
        (self.source / "as_extracted.db").write_bytes(b"not for the app")
        for path in self.source.iterdir():
            path.chmod(0o600)
        self.source.chmod(0o700)
        state = {
            "base": str(self.base),
            "unit": str(self.unit),
            "mount_points": [str(self.new_data)],
            "images": [UNUSED_IMAGE, OLD_IMAGE],
        }
        if runs != "nothing":
            self.make_old_base()
        if runs == "old":
            shutil.copy(
                self.old / "releases" / OLD_RELEASE / "nzgd_map.service", self.unit
            )
            state.update(kind="old", running_image=OLD_IMAGE)
        if runs in ["first", "second"]:
            self.make_new_base(runs)
            state["images"] += [FIRST_IMAGE]
            state.update(running_image=FIRST_IMAGE, mount=str(self.data / OLD))
            state.update(build=OLD_BUILD)
        if runs == "second":
            state["images"] += [SECOND_IMAGE]
            state.update(running_image=SECOND_IMAGE, mount=str(self.data / NEW))
            state.update(build=NEW_BUILD)
        if runs == "nothing":
            state.update(active=False, enabled=False, images=[UNUSED_IMAGE])
        else:
            state["loaded_unit"] = self.unit.read_text()
        if runs in ["old", "nothing"]:
            self.staged = FIRST
            self.make_bundle(self.stage, FIRST, FIRST_IMAGE, OLD_RELEASE, OLD_IMAGE)
            (self.stage / "image.tar.gz").write_text(FIRST_IMAGE + "\n")
        else:
            self.staged = SECOND
            self.make_bundle(self.stage, SECOND, SECOND_IMAGE, FIRST, FIRST_IMAGE)
            (self.stage / "image.tar.gz").write_text(SECOND_IMAGE + "\n")
        self.write_sums()
        super().__init__(folder, **state)

    # -------------------------------------------------------------- setting up

    def on_server(self, text: str, must: list[str]) -> str:
        """TEXT with the server's fixed paths replaced by those of the test."""
        replaced = {
            "/etc/systemd/system/nzgd_map.service": str(self.unit),
            "/mnt/new_data": str(self.new_data),
            "/mnt/mantle_data/nzgd_map": str(self.old),
            "/home/nzgd_map": str(self.home),
            "/usr/bin/docker": "docker",
        }
        for old in must:
            assert old in text, f"{old} is not where the test expects it"
        for old, new in replaced.items():
            text = text.replace(old, new)
        return text

    def make_old_base(self) -> None:
        """The old drive's folder, as release 20261006 left it."""
        release = self.old / "releases" / OLD_RELEASE
        release.mkdir(parents=True)
        shutil.copy(OLD_FILES / "deployment.env", release)
        unit = (OLD_FILES / "nzgd_map.service").read_text()
        (release / "nzgd_map.service").write_text(
            self.on_server(unit, ["/mnt/mantle_data/nzgd_map"])
        )
        for name in ["container-service.sh", "rollback-public.sh"]:
            (release / name).write_text("#!/bin/sh\n# the old release's script\n")
            (release / name).chmod(0o755)
        (self.old / "runtime").mkdir(mode=0o750)
        (self.old / "runtime" / "container.env").write_text(SECRET)
        (self.old / "runtime" / "container.env").chmod(0o640)
        (self.old / STATIONS).write_text("172.63 -43.53 STATION\n")
        (self.old / "nzgd.db").write_bytes(b"the old app's made-up database")

    def make_bundle(
        self,
        folder: Path,
        release: str,
        image: str,
        previous: str,
        previous_image: str,
    ) -> None:
        """The files of a release, with the server's paths replaced."""
        folder.mkdir(parents=True)
        previous_base = self.old if previous == OLD_RELEASE else self.base
        values = {
            "@RELEASE_ID@": release,
            "@IMAGE_ID@": image,
            "@PREVIOUS_RELEASE_ID@": previous,
            "@PREVIOUS_IMAGE_ID@": previous_image,
            "@PREVIOUS_BASE@": str(previous_base),
        }
        for name in ["deployment.env", "nzgd_map.service"]:
            text = (MANTLE / "release-template" / name).read_text()
            for old, new in values.items():
                text = text.replace(old, new)
            (folder / name).write_text(self.on_server(text, ["/mnt/new_data"]))
        paths = {
            "install-public.sh": [
                "/etc/systemd/system/nzgd_map.service",
                "/mnt/new_data",
                "/home/nzgd_map",
                "/usr/bin/docker",
            ],
            "rollback-public.sh": ["/etc/systemd/system/nzgd_map.service"],
            "update-data.sh": ["/etc/systemd/system/nzgd_map.service"],
            "data-lib.sh": [],
            "container-service.sh": [],
            "config.py": [],
        }
        for name, must in paths.items():
            text = self.on_server((MANTLE / name).read_text(), must)
            (folder / name).write_text(text)
            (folder / name).chmod(0o755 if name in EXECUTABLE else 0o644)

    def make_new_base(self, runs: str) -> None:
        """The new base, as the installer leaves it after FIRST (and SECOND)."""
        for path in [self.base, self.data, self.base / "releases"]:
            path.mkdir(parents=True, exist_ok=True)
        self.make_installed(FIRST, FIRST_IMAGE, OLD_RELEASE, OLD_IMAGE)
        current, previous = OLD, EARLIER
        if runs == "second":
            self.make_installed(SECOND, SECOND_IMAGE, FIRST, FIRST_IMAGE)
            current, previous = NEW, OLD
            make_version(self.data / NEW, NEW_BUILD)
        for name, build in [(EARLIER, EARLIER_BUILD), (OLD, OLD_BUILD)]:
            make_version(self.data / name, build)
        (self.data / "current").symlink_to(current)
        (self.data / "previous").symlink_to(previous)
        (self.data / STATIONS).write_text("172.63 -43.53 STATION\n")
        (self.base / "runtime").mkdir(mode=0o750)
        secret = self.base / "runtime" / "container.env"
        secret.write_text(SECRET)
        secret.chmod(0o640)
        release = SECOND if runs == "second" else FIRST
        (self.base / "update-data").symlink_to(f"releases/{release}/update-data.sh")
        shutil.copy(self.base / "releases" / release / "nzgd_map.service", self.unit)

    def make_installed(
        self, release: str, image: str, previous: str, previous_image: str
    ) -> None:
        folder = self.base / "releases" / release
        self.make_bundle(folder, release, image, previous, previous_image)
        if previous == OLD_RELEASE:
            before = self.old / "releases" / OLD_RELEASE / "nzgd_map.service"
        else:
            before = self.base / "releases" / previous / "nzgd_map.service"
        shutil.copy(before, folder / "previous-nzgd_map.service")

    def write_sums(self) -> None:
        names = sorted(path.name for path in self.stage.iterdir())
        lines = [
            f"{hashlib.sha256((self.stage / name).read_bytes()).hexdigest()}  {name}"
            for name in names
        ]
        (self.stage / "SHA256SUMS").write_text("\n".join(lines) + "\n")

    def after_start(self) -> None:
        """Note the owners that the setting up gave as root."""
        state = self.state()
        for path in [self.base / "runtime" / "container.env"]:
            if path.exists():
                found = path.stat()
                state["owners"][f"{found.st_dev}:{found.st_ino}"] = "root:nzgd_map"
        self.set(owners=state["owners"])

    # ------------------------------------------------------------ running

    def result(self, returncode: int, output: str) -> Run:
        run = super().result(returncode, output)
        assert not list(self.elsewhere.glob("*.imported")), "python3 without -I"
        return run

    def install(self, *arguments: str, **options: object) -> Run:
        """Run the staged installer, from another folder, to its end."""
        script = str(self.stage / "install-public.sh")
        return self.execute(["bash", script, *arguments], cwd=self.elsewhere, **options)

    def start_install(self, *arguments: str, **options: object):
        script = str(self.stage / "install-public.sh")
        return self.launch(["bash", script, *arguments], cwd=self.elsewhere, **options)

    def start_rollback(self, release: str, *arguments: str, **options: object):
        script = str(self.base / "releases" / release / "rollback-public.sh")
        return self.launch(["bash", script, *arguments], cwd=self.elsewhere, **options)

    def rollback(self, release: str, *arguments: str, **options: object) -> Run:
        script = str(self.base / "releases" / release / "rollback-public.sh")
        return self.execute(["bash", script, *arguments], cwd=self.elsewhere, **options)

    def links(self) -> dict[str, str | None]:
        return links(self.data)

    def unit_of(self, release: str) -> str:
        if release == OLD_RELEASE:
            return (
                self.old / "releases" / OLD_RELEASE / "nzgd_map.service"
            ).read_text()
        return (self.base / "releases" / release / "nzgd_map.service").read_text()


def make(tmp_path: Path, runs: str) -> Mantle:
    mantle = Mantle(tmp_path, runs)
    mantle.after_start()
    return mantle


def position(run: Run, wanted: Callable[[list[str]], bool], after: int = -1) -> int:
    """The index of the first call after AFTER that WANTED accepts."""
    for index, call in enumerate(run.state["calls"]):
        if index > after and wanted(call):
            return index
    raise AssertionError(f"no such call after call {after}: {run.state['calls']}")


def systemctl(action: str) -> Callable[[list[str]], bool]:
    return lambda call: call[:2] == ["systemctl", action]


def installs(target: Path) -> Callable[[list[str]], bool]:
    return lambda call: call[0] == "install" and call[-1] == str(target)


def assert_untouched(mantle: Mantle, run: Run, unit: str, image: str) -> None:
    """The service was not touched: its unit, its image, no stop and no start."""
    assert run.returncode != 0
    assert mantle.unit.read_text() == unit
    assert run.state["active"] and run.state["running_image"] == image
    for action in ["stop", "start", "restart", "daemon-reload", "enable"]:
        assert not run.calls("systemctl").count([action, "nzgd_map.service"])
    assert not any(call[:1] == ["daemon-reload"] for call in run.calls("systemctl"))


def assert_no_secret(run: Run, key: str) -> None:
    assert key not in run.output
    assert key not in json.dumps(run.state["calls"])


# ======================================================== the move, all well


@dataclass
class Moved:
    """The move, made once and looked at by several tests."""

    mantle: Mantle
    run: Run
    old: dict
    source: dict


@pytest.fixture(scope="module")
def moved(tmp_path_factory: pytest.TempPathFactory) -> Moved:
    mantle = make(tmp_path_factory.mktemp("move"), "old")
    # Every argument of python3 and ln is recorded, the real commands work.
    mantle.record("python3")
    mantle.record("ln")
    old, source = tree(mantle.old), tree(mantle.source)
    run = mantle.install("--update", "--data", str(mantle.source))
    return Moved(mantle, run, old, source)


def test_the_move_from_beginning_to_end(moved: Moved):
    mantle, run = moved.mantle, moved.run
    assert run.returncode == 0, run.output
    assert run.last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    base = mantle.base
    found = {
        name: (oct(entry[0] & 0o7777), entry[3])
        for name, entry in tree(base).items()
        if name != "data/.lock"
    }
    release = f"releases/{FIRST}"
    expected = {
        ".": ("0o755", ""),
        "data": ("0o755", ""),
        "data/current": (found["data/current"][0], SOURCE_VERSION),
        f"data/{SOURCE_VERSION}": ("0o755", ""),
        f"data/{STATIONS}": ("0o644", ""),
        "releases": ("0o755", ""),
        release: ("0o755", ""),
        f"{release}/previous-nzgd_map.service": ("0o644", ""),
        "runtime": ("0o750", ""),
        "runtime/container.env": ("0o640", ""),
        "update-data": (found["update-data"][0], f"releases/{FIRST}/update-data.sh"),
    }
    expected.update({f"data/{SOURCE_VERSION}/{name}": ("0o644", "") for name in FILES})
    expected.update({f"{release}/{name}": ("0o755", "") for name in EXECUTABLE})
    expected.update({f"{release}/{name}": ("0o644", "") for name in READABLE})
    assert found == expected
    for name in FILES:
        copy = base / "data" / SOURCE_VERSION / name
        assert copy.read_bytes() == (mantle.source / name).read_bytes()
    for name in EXECUTABLE + READABLE:
        assert (base / release / name).read_bytes() == (
            mantle.stage / name
        ).read_bytes()
    for path in [base, base / "data", base / "releases", base / release]:
        assert mantle.owner(path) == "root:root"
    assert mantle.owner(base / "runtime") == "root:nzgd_map"
    assert mantle.owner(base / "data" / SOURCE_VERSION / "curated.db") == "root:root"
    # The unit that ran before is kept beside the release, for the rollback.
    previous = (base / release / "previous-nzgd_map.service").read_text()
    assert previous == mantle.unit_of(OLD_RELEASE)

    # The new release runs, on the data given.
    assert mantle.unit.read_text() == mantle.unit_of(FIRST)
    state = run.state
    assert state["active"] and state["running_image"] == FIRST_IMAGE
    assert state["mount"] == str(base / "data" / SOURCE_VERSION)
    assert state["starts"] == [FIRST] and state["enabled"]
    assert state["checked"] == [str(base / "data" / SOURCE_VERSION)]
    assert state["checked_images"] == [FIRST_IMAGE]
    assert state["settings_checked"] == [
        [str(base / "data" / SOURCE_VERSION), FIRST_IMAGE]
    ]
    assert ["verify", str(base / release / "nzgd_map.service")] in run.calls(
        "systemd-analyze"
    )
    assert not run.calls("journalctl")

    # The old service is stopped first; then the data's link, the unit, start.
    stop = position(run, systemctl("stop"))
    link = position(
        run, lambda call: call[0] == "ln" and call[-1].endswith(".current.new")
    )
    unit = position(run, installs(mantle.unit), link)
    reload = position(run, systemctl("daemon-reload"), unit)
    position(run, systemctl("start"), position(run, systemctl("enable"), reload))
    assert stop < link

    # The image was loaded after the free space was told.
    lines = run.lines
    free = next(
        i for i, line in enumerate(lines) if line.startswith("Free space under")
    )
    assert free < next(i for i, line in enumerate(lines) if line.startswith("Loading"))
    assert ["image", "load"] in [call[5:] for call in run.calls("sudo")]
    assert lines[lines.index(UNUSED) + 1 : -1] == [UNUSED_IMAGE]
    assert OLDER not in lines

    # Nothing on the old drive changed, nor in the bot's folder.
    assert tree(mantle.old) == moved.old
    assert tree(mantle.source) == moved.source


def test_the_secret_and_the_stations_come_from_the_previous_base(moved: Moved):
    mantle = moved.mantle
    secret = mantle.base / "runtime" / "container.env"
    assert (
        secret.read_bytes() == (mantle.old / "runtime" / "container.env").read_bytes()
    )
    assert secret.stat().st_mode & 0o777 == 0o640
    assert mantle.owner(secret) == "root:nzgd_map"
    stations = mantle.data / STATIONS
    assert stations.read_bytes() == (mantle.old / STATIONS).read_bytes()
    assert stations.stat().st_mode & 0o777 == 0o644
    assert mantle.owner(stations) == "root:root"
    assert "Copying the session key" in moved.run.output


def test_the_stations_of_a_previous_base_of_the_new_kind_are_in_its_data(
    tmp_path: Path,
):
    # A later move, from a base of this kind on another drive: there the
    # station file lies in data/, not at the top.
    mantle = make(tmp_path, "old")
    (mantle.old / "data").mkdir()
    (mantle.old / STATIONS).rename(mantle.old / "data" / STATIONS)
    run = mantle.install("--update", "--data", str(mantle.source))
    assert run.last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    copied = (mantle.data / STATIONS).read_bytes()
    assert copied == (mantle.old / "data" / STATIONS).read_bytes()


def test_update_data_is_linked_after_a_success(moved: Moved):
    link = moved.mantle.base / "update-data"
    assert os.readlink(link) == f"releases/{FIRST}/update-data.sh"
    assert link.resolve() == moved.mantle.base / "releases" / FIRST / "update-data.sh"


def test_no_secret_in_any_output_nor_in_any_argument(moved: Moved):
    assert moved.run.calls("python3")  # its arguments were seen
    assert_no_secret(moved.run, KEY)


# ================================================ a later release, all well


def test_data_given_with_a_release_is_checked_by_the_new_image(tmp_path: Path):
    mantle = make(tmp_path, "first")
    run = mantle.install("--update", "--data", str(mantle.source))
    assert run.returncode == 0, run.output
    assert run.last == done(SECOND, SOURCE_VERSION, NEW_BUILD)
    version = str(mantle.data / SOURCE_VERSION)
    assert run.state["checked"] == [version]
    assert run.state["checked_images"] == [SECOND_IMAGE]
    assert run.state["settings_checked"] == [[version, SECOND_IMAGE]]
    assert mantle.links() == {"current": SOURCE_VERSION, "previous": OLD}
    assert run.state["running_image"] == SECOND_IMAGE and run.state["mount"] == version
    assert (
        os.readlink(mantle.base / "update-data") == f"releases/{SECOND}/update-data.sh"
    )
    lines = run.lines
    assert lines[lines.index(UNUSED) + 1 : lines.index(OLDER)] == [
        UNUSED_IMAGE,
        OLD_IMAGE,
    ]
    assert lines[lines.index(OLDER) + 1 : -1] == [str(mantle.data / EARLIER)]
    previous = mantle.base / "releases" / SECOND / "previous-nzgd_map.service"
    assert previous.read_text() == mantle.unit_of(FIRST)
    assert "Loading" in run.output and "Copying the session key" not in run.output


def test_a_later_release_serves_the_data_that_runs(tmp_path: Path):
    mantle = make(tmp_path, "first")
    before = tree(mantle.data)
    run = mantle.install("--update")
    assert run.returncode == 0, run.output
    assert run.last == done(SECOND, OLD, OLD_BUILD)
    # The data that runs is checked with the new image, and stays as it is.
    assert run.state["checked"] == [str(mantle.data / OLD)]
    assert run.state["checked_images"] == [SECOND_IMAGE]
    after = tree(mantle.data)
    assert {name: after[name] for name in before if name != "."} == {
        name: found for name, found in before.items() if name != "."
    }
    assert sorted(after) == sorted([*before, ".lock"])
    assert run.state["running_image"] == SECOND_IMAGE
    assert mantle.unit.read_text() == mantle.unit_of(SECOND)


def test_a_machine_where_the_app_does_not_run(tmp_path: Path):
    mantle = make(tmp_path, "nothing")
    mantle.data.mkdir(parents=True)
    (mantle.data / STATIONS).write_text("172.63 -43.53 STATION\n")
    mantle.record("python3")
    run = mantle.install("--data", str(mantle.source))
    assert run.returncode == 0, run.output
    assert run.last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    secret = mantle.base / "runtime" / "container.env"
    assert secret.stat().st_mode & 0o777 == 0o640
    assert mantle.owner(secret) == "root:nzgd_map"
    key = secret.read_text().removeprefix("SECRET_KEY=").strip()
    assert len(key) == 64 and int(key, 16) >= 0
    assert_no_secret(run, key)
    assert mantle.unit.read_text() == mantle.unit_of(FIRST)
    assert run.state["enabled"] and run.state["running_image"] == FIRST_IMAGE
    assert not (mantle.base / "releases" / FIRST / "previous-nzgd_map.service").exists()


# ================================================================== refusals


def test_a_first_install_on_a_new_base_needs_data(tmp_path: Path):
    mantle = make(tmp_path, "old")
    run = mantle.install("--update")
    assert run.last == NO_DATA
    assert not mantle.base.exists()
    assert_untouched(mantle, run, mantle.unit_of(OLD_RELEASE), OLD_IMAGE)


@pytest.mark.parametrize("script", ["install", "rollback"])
@pytest.mark.parametrize("who", [{"uid": "1000"}, {"hostname": "hypocentre"}])
def test_it_runs_only_with_sudo_on_mantle(
    tmp_path: Path, script: str, who: dict[str, str]
):
    mantle = make(tmp_path, "second")
    if script == "install":
        run = mantle.install("--update", **who)
    else:
        run = mantle.rollback(SECOND, **who)
    assert run.last == GUARD
    assert {call[0] for call in run.state["calls"]} <= {"id", "hostname"}
    assert not (mantle.data / ".lock").exists()


@pytest.mark.parametrize(
    "arguments",
    [
        ["--force"],
        ["--update", "--update"],
        ["--data"],
        ["--data", "--update"],
        ["--update", "--data", ""],
        ["SOURCE"],
        ["--data", "SOURCE", "--data", "SOURCE"],
    ],
)
def test_wrong_usage_of_the_installer_is_refused(tmp_path: Path, arguments: list[str]):
    mantle = make(tmp_path, "first")
    run = mantle.install(
        *[str(mantle.source) if a == "SOURCE" else a for a in arguments]
    )
    assert run.last == USAGE
    assert run.returncode != 0
    assert not run.calls("systemctl") and not run.calls("sudo")


@pytest.mark.parametrize(
    "arguments", [["--force"], ["--with-data", "--with-data"], [""]]
)
def test_wrong_usage_of_the_rollback_is_refused(tmp_path: Path, arguments: list[str]):
    mantle = make(tmp_path, "second")
    run = mantle.rollback(SECOND, *arguments)
    assert run.last == ROLLBACK_USAGE
    assert run.returncode != 0
    assert not run.calls("systemctl") and not run.calls("sudo")


@pytest.mark.parametrize("fault", ["another unit", "a drop-in", "stopped", "unhealthy"])
def test_an_update_needs_the_previous_release_running_and_healthy(
    tmp_path: Path, fault: str
):
    mantle = make(tmp_path, "first")
    if fault == "another unit":
        mantle.unit.write_text(mantle.unit.read_text() + "# changed by hand\n")
    options = {
        "another unit": {},
        "a drop-in": {"drop_ins": "/etc/systemd/system/nzgd_map.service.d/x.conf"},
        "stopped": {"active": False},
        "unhealthy": {"health": "unhealthy"},
    }[fault]
    unit = mantle.unit.read_text()
    run = mantle.install("--update", "--data", str(mantle.source), **options)
    assert run.last == runs_not(FIRST)
    assert run.returncode != 0
    assert mantle.unit.read_text() == unit
    assert not run.calls("systemctl").count(["stop", "nzgd_map.service"])
    assert not (mantle.data / SOURCE_VERSION).exists()
    assert not (mantle.base / "releases" / SECOND).exists()


def test_without_update_a_running_site_is_refused(tmp_path: Path):
    mantle = make(tmp_path, "first")
    run = mantle.install()
    assert run.last == RUNNING
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)


def test_a_missing_station_file_is_refused(tmp_path: Path):
    mantle = make(tmp_path, "old")
    (mantle.old / STATIONS).unlink()
    run = mantle.install("--update", "--data", str(mantle.source))
    assert run.last == (
        f"refused: the station file {STATIONS} is missing: put it in {mantle.data}/"
    )
    assert not mantle.base.exists()
    assert_untouched(mantle, run, mantle.unit_of(OLD_RELEASE), OLD_IMAGE)


@pytest.mark.parametrize("script", ["install", "rollback"])
def test_a_second_run_is_refused_while_one_works(tmp_path: Path, script: str):
    mantle = make(tmp_path, "second" if script == "rollback" else "first")
    unit = mantle.unit.read_text()
    with open(mantle.data / ".lock", "a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if script == "install":
            run = mantle.install("--update", "--data", str(mantle.source))
        else:
            run = mantle.rollback(SECOND)
    assert run.last == LOCKED
    assert_untouched(mantle, run, unit, run.state["running_image"])
    assert not (mantle.data / SOURCE_VERSION).exists()


@pytest.mark.parametrize("fault", ["a file is missing", "the app refuses the data"])
def test_what_data_place_or_the_check_refuses_ends_the_installer(
    tmp_path: Path, fault: str
):
    mantle = make(tmp_path, "first")
    if fault == "a file is missing":
        (mantle.source / "vs30_estimates.db").unlink()
        last = (
            f"refused: {mantle.source} does not hold curated.db, site_context.db "
            "and vs30_estimates.db"
        )
    else:
        source = mantle.source
        shutil.rmtree(source)
        make_version(source, NEW_BUILD, curated_schema_version=2)
        last = SCHEMA_2
    run = mantle.install("--update", "--data", str(mantle.source), check="real")
    assert run.last == last
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)
    assert mantle.links() == {"current": OLD, "previous": EARLIER}
    assert not (mantle.data / SOURCE_VERSION).exists()
    assert not list(mantle.data.glob(".incoming.*"))


def test_data_that_the_new_release_cannot_read_needs_data_given(tmp_path: Path):
    mantle = make(tmp_path, "first")
    shutil.rmtree(mantle.data / OLD)
    make_version(mantle.data / OLD, OLD_BUILD, curated_schema_version=2)
    run = mantle.install("--update", check="real")
    hint = (
        f"Release {SECOND} cannot read the data that data/current names: "
        "give it data that it reads with --data FOLDER."
    )
    assert run.lines[-2:] == [hint, SCHEMA_2]
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)


@pytest.mark.parametrize("fault", ["a staged file differs", "the settings"])
def test_any_other_failure_before_the_service_is_touched(tmp_path: Path, fault: str):
    mantle = make(tmp_path, "first")
    options = {}
    if fault == "a staged file differs":
        with open(mantle.stage / "data-lib.sh", "a") as script:
            script.write("# changed after the sums were made\n")
    else:
        options["settings"] = "fail"
    run = mantle.install("--update", "--data", str(mantle.source), **options)
    assert run.last == STEP_FAILED
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)
    assert mantle.links() == {"current": OLD, "previous": EARLIER}
    assert not (mantle.data / SOURCE_VERSION).exists()
    if fault == "a staged file differs":
        assert "data-lib.sh: FAILED" in run.output
        assert not run.calls("sudo")


def test_a_unit_kept_by_an_earlier_run_is_not_written_over(tmp_path: Path):
    mantle = make(tmp_path, "first")
    kept = mantle.base / "releases" / SECOND / "previous-nzgd_map.service"
    kept.parent.mkdir()
    kept.write_text(mantle.unit_of(FIRST) + "# kept by an earlier run, then changed\n")
    before = kept.read_text()
    run = mantle.install("--update", "--data", str(mantle.source))
    assert run.lines[-2:] == [
        f"{kept} is not the unit that is installed now.",
        STEP_FAILED,
    ]
    assert kept.read_text() == before
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)


# ============================================ the new release does not come up


@pytest.mark.parametrize("fault", ["fail", "other image"])
def test_a_failed_start_returns_the_unit_and_the_data(tmp_path: Path, fault: str):
    mantle = make(tmp_path, "first")
    run = mantle.install("--update", "--data", str(mantle.source), start_faults=[fault])
    assert run.last == back(SECOND, FIRST)
    assert run.returncode != 0
    assert mantle.unit.read_text() == mantle.unit_of(FIRST)
    assert mantle.links() == {"current": OLD, "previous": EARLIER}
    assert not (mantle.data / SOURCE_VERSION).exists()
    state = run.state
    assert state["starts"] == [SECOND, FIRST] and state["restarts"] == [
        SOURCE_VERSION,
        OLD,
    ]
    assert state["running_image"] == FIRST_IMAGE and state["active"]
    assert state["mount"] == str(mantle.data / OLD)
    # The service is stopped before anything is put back: systemd would
    # otherwise start it again by itself, on what it finds.
    start = position(run, systemctl("start"))
    stop = position(run, systemctl("stop"), start)
    unit = position(run, installs(mantle.unit), stop)
    reload = position(run, systemctl("daemon-reload"), unit)
    position(run, systemctl("start"), position(run, systemctl("reset-failed"), reload))
    # The journal of the failed start, taken once the files were back.
    assert state["journal_saw"] == [OLD] and state["journal_unit"] == [FIRST]
    assert run.lines.index(JOURNAL) < len(run.lines) - 1
    assert (
        os.readlink(mantle.base / "update-data") == f"releases/{FIRST}/update-data.sh"
    )


def test_a_failed_move_returns_to_the_old_release_and_can_be_given_again(
    tmp_path: Path,
):
    mantle = make(tmp_path, "old")
    old = tree(mantle.old)
    command = ["--update", "--data", str(mantle.source)]

    run = mantle.install(*command, start_faults=["fail"])
    assert run.last == back(FIRST, OLD_RELEASE)
    assert mantle.unit.read_text() == mantle.unit_of(OLD_RELEASE)
    assert run.state["starts"] == [FIRST, OLD_RELEASE]
    assert run.state["running_image"] == OLD_IMAGE and run.state["kind"] == "old"
    assert mantle.links() == {"current": None, "previous": None}
    assert not (mantle.data / SOURCE_VERSION).exists()
    assert not (mantle.base / "update-data").exists()
    assert tree(mantle.old) == old

    run = mantle.install(*command)
    assert run.last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    assert tree(mantle.old) == old

    # Given once more, it is refused: the release runs already.
    run = mantle.install(*command)
    assert run.lines[-2:] == [
        f"Release {FIRST} is installed already.",
        runs_not(OLD_RELEASE),
    ]
    assert run.state["running_image"] == FIRST_IMAGE


@pytest.mark.parametrize("how", ["failure", "interruption"])
def test_a_failed_return_is_not_called_a_success(tmp_path: Path, how: str):
    mantle = make(tmp_path, "first")
    arguments = ["--update", "--data", str(mantle.source)]
    if how == "failure":
        run = mantle.install(*arguments, every_start_fails=True)
        assert run.last == not_back(SECOND, FIRST)
        assert run.lines.count(JOURNAL) == 2
    else:
        process = mantle.start_install(*arguments, block={"start": [1]})
        mantle.wait_until_blocked("start", process)
        mantle.set(every_start_fails=True)
        mantle.interrupt(process, "SIGHUP")
        run = mantle.finish(process)
        assert run.last == (
            f"failed: interrupted, and release {FIRST} did not come up: "
            "look at nzgd_map.service"
        )
        assert run.lines.count(JOURNAL) == 1
    assert run.returncode != 0
    assert not any(line.startswith("done:") for line in run.lines)
    assert run.lines[-2] == JOURNAL
    # The files are back, and nothing is removed.
    assert mantle.unit.read_text() == mantle.unit_of(FIRST)
    assert mantle.links() == {"current": OLD, "previous": EARLIER}
    assert (mantle.data / SOURCE_VERSION).is_dir()
    assert not run.state["active"]
    # A start that a signal ends never reaches systemd's stand-in.
    starts = [SECOND, FIRST] if how == "failure" else [FIRST]
    assert run.state["starts"] == starts


@pytest.mark.parametrize("how", ["failure", "interruption"])
def test_without_update_a_failed_start_leaves_the_service_stopped(
    tmp_path: Path, how: str
):
    mantle = make(tmp_path, "nothing")
    mantle.data.mkdir(parents=True)
    (mantle.data / STATIONS).write_text("172.63 -43.53 STATION\n")
    if how == "failure":
        run = mantle.install("--data", str(mantle.source), start_faults=["fail"])
        assert run.last == (
            f"failed: release {FIRST} did not come up; the service is stopped, as it was"
        )
        assert run.state["starts"] == [FIRST]
        assert JOURNAL in run.lines
    else:
        process = mantle.start_install(
            "--data", str(mantle.source), block={"start": [1]}
        )
        mantle.wait_until_blocked("start", process)
        mantle.interrupt(process, "SIGTERM", "the whole run")
        run = mantle.finish(process)
        assert run.last == "failed: interrupted; the service is stopped, as it was"
        assert not run.calls("journalctl")
    assert not mantle.unit.exists()
    assert not run.state["enabled"] and not run.state["active"]
    assert mantle.links() == {"current": None, "previous": None}
    assert not (mantle.data / SOURCE_VERSION).exists()


# ============================================================= interruptions


@pytest.mark.parametrize(
    "stage, name, whom",
    [
        ("load", "SIGTERM", "the script"),
        ("check", "SIGHUP", "the whole run"),
        ("start", "SIGINT", "the whole run"),
    ],
)
def test_an_interruption_puts_everything_back(
    tmp_path: Path, stage: str, name: str, whom: str
):
    mantle = make(tmp_path, "old")
    old = tree(mantle.old)
    process = mantle.start_install(
        "--update", "--data", str(mantle.source), block={stage: [1]}
    )
    mantle.wait_until_blocked(stage, process)
    mantle.interrupt(process, name, whom)
    mantle.release_block(stage)
    run = mantle.finish(process)
    assert run.returncode != 0
    if stage == "start":
        assert run.last == f"failed: interrupted; release {OLD_RELEASE} serves again"
        assert run.state["starts"] == [OLD_RELEASE]
        assert not run.calls("journalctl")
    else:
        assert run.last == INTERRUPTED
        assert not run.calls("systemctl").count(["stop", "nzgd_map.service"])
    assert mantle.unit.read_text() == mantle.unit_of(OLD_RELEASE)
    assert run.state["active"] and run.state["running_image"] == OLD_IMAGE
    assert mantle.links() == {"current": None, "previous": None}
    assert not (mantle.data / SOURCE_VERSION).exists()
    assert not list(mantle.data.glob(".incoming.*"))
    assert tree(mantle.old) == old


# ================================================================ rollbacks


@pytest.mark.parametrize("runs", ["second", "first"])
def test_a_rollback_moves_the_update_data_link(tmp_path: Path, runs: str):
    mantle = make(tmp_path, runs)
    release, previous = (SECOND, FIRST) if runs == "second" else (FIRST, OLD_RELEASE)
    data = links(mantle.data)
    run = mantle.rollback(release)
    assert run.returncode == 0, run.output
    assert run.lines[-2:] == [RETAINED, f"done: release {previous} serves again"]
    assert mantle.unit.read_text() == mantle.unit_of(previous)
    assert run.state["starts"] == [previous]
    assert mantle.links() == data
    link = mantle.base / "update-data"
    if runs == "second":
        # The previous release on the same base: its update-data, its check.
        assert os.readlink(link) == f"releases/{FIRST}/update-data.sh"
        assert run.state["checked"] == [str(mantle.data / NEW)]
        assert run.state["checked_images"] == [FIRST_IMAGE]
        assert run.state["running_image"] == FIRST_IMAGE
    else:
        # The old release on the old base reads no data/current, and has no
        # update-data.
        assert not link.exists() and not link.is_symlink()
        assert not run.state["checked"]
        assert run.state["running_image"] == OLD_IMAGE and run.state["kind"] == "old"


def test_a_rollback_with_data_swaps_the_links_before_the_start(tmp_path: Path):
    mantle = make(tmp_path, "second")
    mantle.record("ln")
    run = mantle.rollback(SECOND, "--with-data")
    assert run.returncode == 0, run.output
    assert run.last == f"done: release {FIRST} serves again"
    assert mantle.links() == {"current": OLD, "previous": NEW}
    # The earlier data is checked with the previous image before anything.
    assert run.state["checked"] == [str(mantle.data / OLD)]
    assert run.state["checked_images"] == [FIRST_IMAGE]
    stop = position(run, systemctl("stop"))
    link = position(run, lambda call: call[0] == "ln", stop)
    position(run, systemctl("start"), link)
    assert run.state["restarts"] == [OLD]
    assert run.state["mount"] == str(mantle.data / OLD)
    assert (mantle.data / NEW).is_dir() and (mantle.data / OLD).is_dir()


@pytest.mark.parametrize("previous", ["none", "a link to nothing"])
def test_a_rollback_with_data_needs_earlier_data(tmp_path: Path, previous: str):
    mantle = make(tmp_path, "second")
    (mantle.data / "previous").unlink()
    if previous == "a link to nothing":
        (mantle.data / "previous").symlink_to("2026-01-01_gex-0.1.0")
    run = mantle.rollback(SECOND, "--with-data")
    assert run.last == NO_EARLIER
    assert_untouched(mantle, run, mantle.unit_of(SECOND), SECOND_IMAGE)


def test_a_rollback_with_data_to_the_old_base_is_refused(tmp_path: Path):
    mantle = make(tmp_path, "first")
    run = mantle.rollback(FIRST, "--with-data")
    assert run.last == (
        f"refused: release {OLD_RELEASE} does not read data/current; "
        "leave out --with-data"
    )
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)
    assert mantle.links() == {"current": OLD, "previous": EARLIER}


def test_a_rollback_to_a_release_that_cannot_read_the_data_is_refused(tmp_path: Path):
    mantle = make(tmp_path, "second")
    shutil.rmtree(mantle.data / NEW)
    make_version(mantle.data / NEW, NEW_BUILD, curated_schema_version=2)
    run = mantle.rollback(SECOND, check="real")
    assert run.lines[-2:] == [
        f"If release {SECOND} was installed together with its data, give --with-data.",
        SCHEMA_2,
    ]
    assert run.state["checked_images"] == [FIRST_IMAGE]
    assert_untouched(mantle, run, mantle.unit_of(SECOND), SECOND_IMAGE)


def test_a_rollback_of_a_release_that_does_not_run_is_refused(tmp_path: Path):
    mantle = make(tmp_path, "second")
    mantle.unit.write_text("[Unit]\nDescription=Something else\n")
    run = mantle.rollback(SECOND)
    assert run.last == f"refused: the release that runs is not {SECOND}"
    assert_untouched(mantle, run, "[Unit]\nDescription=Something else\n", SECOND_IMAGE)


def test_a_rollback_without_the_previous_image_changes_nothing(tmp_path: Path):
    mantle = make(tmp_path, "second")
    mantle.set(images=[SECOND_IMAGE])
    run = mantle.rollback(SECOND)
    assert run.last == STEP_FAILED
    assert_untouched(mantle, run, mantle.unit_of(SECOND), SECOND_IMAGE)


def test_a_rollback_interrupted_while_it_checks_changes_nothing(tmp_path: Path):
    mantle = make(tmp_path, "second")
    process = mantle.start_rollback(SECOND, block={"check": [1]})
    mantle.wait_until_blocked("check", process)
    mantle.interrupt(process, "SIGINT")
    run = mantle.finish(process)
    assert run.last == INTERRUPTED
    assert_untouched(mantle, run, mantle.unit_of(SECOND), SECOND_IMAGE)


def test_a_rollback_that_has_begun_is_not_stopped_by_signals(tmp_path: Path):
    mantle = make(tmp_path, "second")
    process = mantle.start_rollback(SECOND, "--with-data", block={"start": [1]})
    mantle.wait_until_blocked("start", process)
    for name in ["SIGHUP", "SIGINT", "SIGTERM"]:
        mantle.interrupt(process, name)
    mantle.release_block("start")
    run = mantle.finish(process)
    assert run.returncode == 0, run.output
    assert run.last == f"done: release {FIRST} serves again"
    assert mantle.links() == {"current": OLD, "previous": NEW}
    assert run.state["running_image"] == FIRST_IMAGE


def test_a_rollback_whose_release_does_not_come_up_says_so(tmp_path: Path):
    mantle = make(tmp_path, "second")
    run = mantle.rollback(SECOND, start_faults=["fail"])
    assert (
        run.last == f"failed: release {FIRST} did not come up: look at nzgd_map.service"
    )
    assert run.returncode != 0
    assert RETAINED not in run.lines
    assert run.lines[-2] == JOURNAL
    assert mantle.unit.read_text() == mantle.unit_of(FIRST)
    assert (
        os.readlink(mantle.base / "update-data") == f"releases/{SECOND}/update-data.sh"
    )
