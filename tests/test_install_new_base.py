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
import re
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
# A version that update-data brings after a release was installed.
LATER, LATER_BUILD = "2027-02-01_gex-1.1.0", "2027-02-01T00:00:00Z-later05"
# The bot's folder is named "databases": its version is named for its build.
SOURCE_VERSION = "build-" + NEW_BUILD.replace(":", "")

EXECUTABLE = ["container-service.sh", "install-public.sh", "rollback-public.sh"]
EXECUTABLE += ["update-data.sh", "auto-update.sh"]
READABLE = ["SHA256SUMS", "config.py", "data-lib.sh", "deployment.env"]
READABLE += ["image.tar.gz", "nzgd_map.service"]
# The units of automatic updates, the same in every release.
SERVICE, TIMER = "nzgd_map-auto-update.service", "nzgd_map-auto-update.timer"
READABLE += ["slack_post.py", SERVICE, TIMER]
ADDRESS = "https://hooks.slack.com/services/T0000/B0000/xxxxxxxxxxxxxxxx"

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
SETTINGS = (
    "deployment.env does not hold the settings of a release that "
    "make-release-files.sh writes."
)
ON = "Automatic updates are on."
NOT_VERIFIED = (
    "systemd-analyze refused the units of automatic updates; they were not installed."
)


def done(release: str, version: str, build: str) -> str:
    return f"done: release {release} serves {version} (build {build})"


def off_now(previous: str) -> str:
    """What a rollback says where it switched automatic updates off."""
    return (
        "Automatic updates are off now, and their units are removed: "
        f"release {previous} has none."
    )


def off(base: Path) -> str:
    return f"Automatic updates are off; to switch them on: sudo {base}/auto-update on"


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
        self.service_unit = folder / "systemd" / SERVICE
        self.timer_unit = folder / "systemd" / TIMER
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
            "timer_unit": str(self.timer_unit),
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
            f"/etc/systemd/system/{SERVICE}": str(self.service_unit),
            f"/etc/systemd/system/{TIMER}": str(self.timer_unit),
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
        units = [f"/etc/systemd/system/{SERVICE}", f"/etc/systemd/system/{TIMER}"]
        paths = {
            "install-public.sh": [
                "/etc/systemd/system/nzgd_map.service",
                *units,
                "/mnt/new_data",
                "/home/nzgd_map",
                "/usr/bin/docker",
            ],
            "rollback-public.sh": ["/etc/systemd/system/nzgd_map.service", *units],
            "update-data.sh": ["/etc/systemd/system/nzgd_map.service"],
            "auto-update.sh": [f"/etc/systemd/system/{TIMER}"],
            "data-lib.sh": [],
            "container-service.sh": [],
            "config.py": [],
            "slack_post.py": [],
            SERVICE: ["/mnt/new_data"],
            TIMER: [],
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
            # SECOND was installed with NEW while OLD served.
            (self.base / "releases" / SECOND / "previous-data").write_text(OLD + "\n")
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
        # Automatic updates, as the installer left them: the timer is off.
        (self.base / "auto-update-state").mkdir()
        (self.base / "auto-update").symlink_to(f"releases/{release}/auto-update.sh")
        for path in [self.service_unit, self.timer_unit]:
            shutil.copy(self.base / "releases" / release / path.name, path)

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
        names = sorted(
            path.name for path in self.stage.iterdir() if path.name != "SHA256SUMS"
        )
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

    def update_data(self, *arguments: str, **options: object) -> Run:
        """Run update-data through the base's link, as the README gives it."""
        command = [str(self.base / "update-data"), *arguments]
        return self.execute(command, cwd=self.elsewhere, **options)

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
        "auto-update": (found["auto-update"][0], f"releases/{FIRST}/auto-update.sh"),
        "auto-update-state": ("0o755", ""),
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
    # What the rollback --with-data goes back to: the data served before.
    assert (
        mantle.base / "releases" / SECOND / "previous-data"
    ).read_text() == OLD + "\n"


def test_a_reader_named_in_the_environment_is_not_taken(tmp_path: Path):
    mantle = make(tmp_path, "first")
    mantle.record("cp")
    run = mantle.install(
        "--update", "--data", str(mantle.source), extra={"data_reader": "setpriv"}
    )
    assert run.returncode == 0, run.output
    assert run.last == done(SECOND, SOURCE_VERSION, NEW_BUILD)
    # Root copies the source, as the installer always does.
    assert sorted(call[1] for call in run.calls("cp")) == sorted(
        str(mantle.source / name) for name in FILES
    )
    assert not run.calls("setpriv") and run.state["groups_asked"] == []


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
    previous_data = mantle.base / "releases" / SECOND / "previous-data"
    assert previous_data.read_text() == OLD + "\n"
    assert previous_data.stat().st_mode & 0o777 == 0o644


def test_the_data_that_runs_is_read_once_the_lock_is_held(tmp_path: Path):
    mantle = make(tmp_path, "first")
    process = mantle.start_install("--update", block={"install": [1]})
    mantle.wait_until_blocked("install", process)
    # update-data switches the data while the installer waits for the lock.
    (mantle.data / "current.new").symlink_to(EARLIER)
    (mantle.data / "current.new").rename(mantle.data / "current")
    mantle.release_block("install")
    run = mantle.finish(process)
    assert run.last == done(SECOND, EARLIER, EARLIER_BUILD)
    assert run.state["checked"] == [str(mantle.data / EARLIER)]
    previous_data = mantle.base / "releases" / SECOND / "previous-data"
    assert previous_data.read_text() == EARLIER + "\n"


def test_a_machine_where_the_app_does_not_run(tmp_path: Path):
    mantle = make(tmp_path, "nothing")
    mantle.data.mkdir(parents=True)
    (mantle.data / STATIONS).write_text("172.63 -43.53 STATION\n")
    mantle.record("python3")
    run = mantle.install("--data", str(mantle.source))
    assert run.returncode == 0, run.output
    assert run.last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    # The question whether a unit is enabled, where none is, says nothing.
    assert "Failed to get unit file state" not in run.output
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


@pytest.mark.parametrize(
    "fault", ["another unit", "a drop-in", "stopped", "unhealthy", "no image"]
)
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
        "no image": {"images": [UNUSED_IMAGE, OLD_IMAGE]},
    }[fault]
    unit = mantle.unit.read_text()
    run = mantle.install("--update", "--data", str(mantle.source), **options)
    assert run.last == runs_not(FIRST)
    assert run.returncode != 0
    if fault == "no image":
        assert run.lines[-2] == (
            f"The image of release {FIRST}, {FIRST_IMAGE}, "
            "is not in the Docker of nzgd_map."
        )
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


def test_a_release_for_another_base_is_refused(tmp_path: Path):
    mantle = make(tmp_path, "old")
    env = mantle.stage / "deployment.env"
    env.write_text(env.read_text().replace(str(mantle.base), str(mantle.old), 1))
    mantle.write_sums()
    old = tree(mantle.old)
    run = mantle.install("--update", "--data", str(mantle.source))
    reason = (
        f"deployment.env gives NZGD_MAP_BASE={mantle.old}; "
        f"this installer installs only in {mantle.base}."
    )
    assert run.lines[-2:] == [reason, STEP_FAILED]
    assert tree(mantle.old) == old
    assert not mantle.base.exists()
    assert_untouched(mantle, run, mantle.unit_of(OLD_RELEASE), OLD_IMAGE)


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


@pytest.mark.parametrize("script", ["installer", "rollback"])
def test_without_curl_nothing_is_touched(tmp_path: Path, script: str):
    mantle = make(tmp_path, "first" if script == "installer" else "second")
    (mantle.bin / "curl").unlink()
    before = tree(mantle.base)
    if script == "installer":
        run = mantle.install("--update", "--data", str(mantle.source))
        unit, image = mantle.unit_of(FIRST), FIRST_IMAGE
    else:
        run = mantle.rollback(SECOND)
        unit, image = mantle.unit_of(SECOND), SECOND_IMAGE
    assert run.lines[-2:] == ["curl is not on this machine.", STEP_FAILED]
    assert_untouched(mantle, run, unit, image)
    assert tree(mantle.base) == before


# ============================================ the new release does not come up


def kept(mantle: Mantle) -> str:
    """The line that names the data folder a failed run of SECOND keeps."""
    folder = mantle.data / SOURCE_VERSION
    return (
        f"{folder} is kept: once release {FIRST} serves again, "
        "the same command, given again, uses it."
    )


def test_a_failed_step_of_the_putting_back_starts_nothing(tmp_path: Path):
    mantle = make(tmp_path, "first")
    process = mantle.start_install(
        "--update", "--data", str(mantle.source), block={"start": [1]}
    )
    mantle.wait_until_blocked("start", process)
    # The unit that was kept cannot be put back: a folder is in its place.
    saved = mantle.base / "releases" / SECOND / "previous-nzgd_map.service"
    saved.unlink()
    saved.mkdir()
    mantle.set(start_faults=["fail"])
    mantle.release_block("start")
    run = mantle.finish(process)
    assert run.last == not_back(SECOND, FIRST)
    assert f"Starting release {FIRST} again" not in run.output
    assert run.lines.count(JOURNAL) == 1
    assert run.lines[-2] == kept(mantle)
    assert run.state["starts"] == [SECOND]
    # The links are back all the same.
    assert mantle.links() == {"current": OLD, "previous": EARLIER}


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
    assert run.lines[-3:-1] == [JOURNAL, kept(mantle)]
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


@pytest.mark.parametrize("enabled", [False, True])
def test_without_update_the_unit_is_left_enabled_or_disabled_as_it_was(
    tmp_path: Path, enabled: bool
):
    # Release 20261006 is installed, stopped by hand, and enabled or not.
    mantle = make(tmp_path, "old")
    mantle.set(active=False, enabled=enabled)
    run = mantle.install("--data", str(mantle.source), start_faults=["fail"])
    assert run.last == (
        f"failed: release {FIRST} did not come up; the service is stopped, as it was"
    )
    assert mantle.unit.read_text() == mantle.unit_of(OLD_RELEASE)
    assert run.state["enabled"] == enabled
    assert ["disable", "--quiet", "nzgd_map.service"] in run.calls(
        "systemctl"
    ) or enabled


def test_without_update_a_kept_folder_waits_for_the_unit_to_be_put_back(
    tmp_path: Path,
):
    # Release 20261006 is installed and stopped by hand.
    mantle = make(tmp_path, "old")
    mantle.set(active=False)
    process = mantle.start_install("--data", str(mantle.source), block={"start": [1]})
    mantle.wait_until_blocked("start", process)
    # The unit that was kept cannot be put back: a folder is in its place.
    saved = mantle.base / "releases" / FIRST / "previous-nzgd_map.service"
    saved.unlink()
    saved.mkdir()
    mantle.set(start_faults=["fail"])
    mantle.release_block("start")
    run = mantle.finish(process)
    assert run.last == (
        f"failed: release {FIRST} did not come up; the service is stopped, as it was"
    )
    assert run.lines[-2] == (
        f"{mantle.data / SOURCE_VERSION} is kept: once nzgd_map.service and the "
        "links in data/ are as they were, the same command, given again, uses it."
    )
    assert (mantle.data / SOURCE_VERSION).is_dir()


# ================================================ the same data given again


def test_the_same_data_after_the_move_was_rolled_back(tmp_path: Path):
    mantle = make(tmp_path, "old")
    command = ["--update", "--data", str(mantle.source)]
    assert mantle.install(*command).last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    run = mantle.rollback(FIRST)
    assert run.last == f"done: release {OLD_RELEASE} serves again"
    # data/current still names the version on the new base: it is used, and
    # no link is switched.
    run = mantle.install(*command)
    assert run.last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    assert (
        f"data/current names {SOURCE_VERSION} already: it is used as it is, "
        "and no link is switched." in run.lines
    )
    assert mantle.links() == {"current": SOURCE_VERSION, "previous": None}
    assert run.state["checked"][-1:] == [str(mantle.data / SOURCE_VERSION)]


def test_the_same_data_after_neither_release_came_up(tmp_path: Path):
    mantle = make(tmp_path, "first")
    command = ["--update", "--data", str(mantle.source)]
    run = mantle.install(*command, every_start_fails=True)
    assert run.last == not_back(SECOND, FIRST)
    # Someone brings release FIRST up again by hand, then gives the command.
    mantle.set(every_start_fails=False)
    mantle.execute([str(mantle.bin / "systemctl"), "start", "nzgd_map.service"])
    mantle.record("cp")
    run = mantle.install(*command)
    assert run.last == done(SECOND, SOURCE_VERSION, NEW_BUILD)
    assert f"data/{SOURCE_VERSION} holds the same data, and is used as it is." in (
        run.lines
    )
    assert not run.calls("cp")
    assert mantle.links() == {"current": SOURCE_VERSION, "previous": OLD}


def test_the_same_data_after_a_rollback_with_data(tmp_path: Path):
    mantle = make(tmp_path, "first")
    command = ["--update", "--data", str(mantle.source)]
    assert mantle.install(*command).last == done(SECOND, SOURCE_VERSION, NEW_BUILD)
    assert mantle.rollback(SECOND, "--with-data").last == (
        f"done: release {FIRST} serves again"
    )
    assert mantle.links() == {"current": OLD, "previous": SOURCE_VERSION}
    run = mantle.install(*command)
    assert run.last == done(SECOND, SOURCE_VERSION, NEW_BUILD)
    assert mantle.links() == {"current": SOURCE_VERSION, "previous": OLD}


def test_a_version_folder_under_data_is_used_as_it_is(tmp_path: Path):
    mantle = make(tmp_path, "first")
    mantle.record("cp")
    mantle.record("cmp")
    run = mantle.install("--update", "--data", str(mantle.data / EARLIER))
    assert run.last == done(SECOND, EARLIER, EARLIER_BUILD)
    assert mantle.links() == {"current": EARLIER, "previous": OLD}
    assert not run.calls("cp")
    assert not any(call[-1].endswith(".db") for call in run.calls("cmp"))
    assert run.state["checked"] == [str(mantle.data / EARLIER)]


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


def test_a_rollback_with_data_goes_back_to_the_earlier_data_before_the_start(
    tmp_path: Path,
):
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


@pytest.mark.parametrize("earlier", ["not named", "removed"])
def test_a_rollback_with_data_needs_earlier_data(tmp_path: Path, earlier: str):
    mantle = make(tmp_path, "second")
    if earlier == "not named":
        (mantle.base / "releases" / SECOND / "previous-data").unlink()
    else:
        shutil.rmtree(mantle.data / OLD)
    run = mantle.rollback(SECOND, "--with-data")
    assert run.last == NO_EARLIER
    if earlier == "removed":
        assert run.lines[-2] == (
            f"data/{OLD}, the data that release {FIRST} served, is not here any more."
        )
    assert_untouched(mantle, run, mantle.unit_of(SECOND), SECOND_IMAGE)
    assert mantle.links() == {"current": NEW, "previous": OLD}


def test_a_rollback_with_data_after_a_later_update_of_the_data(tmp_path: Path):
    mantle = make(tmp_path, "second")
    later = make_version(mantle.folder / "upload" / LATER, LATER_BUILD)
    run = mantle.update_data(str(later))
    assert run.last.startswith(f"done: the site serves {LATER}"), run.output
    assert mantle.links() == {"current": LATER, "previous": NEW}
    # OLD is no longer data/previous, but the rollback goes back to it, so it
    # is not offered for removal.
    assert str(mantle.data / OLD) not in run.lines
    run = mantle.rollback(SECOND, "--with-data")
    assert run.last == f"done: release {FIRST} serves again"
    assert mantle.links() == {"current": OLD, "previous": LATER}
    assert run.state["checked"][-1] == str(mantle.data / OLD)
    assert run.state["mount"] == str(mantle.data / OLD)


@pytest.mark.parametrize("runs", ["second", "first"])
def test_a_rollback_given_twice_changes_nothing_the_second_time(
    tmp_path: Path, runs: str
):
    mantle = make(tmp_path, runs)
    release, previous = (SECOND, FIRST) if runs == "second" else (FIRST, OLD_RELEASE)
    arguments = ["--with-data"] if runs == "second" else []
    assert mantle.rollback(release, *arguments).last == (
        f"done: release {previous} serves again"
    )
    data = mantle.links()
    calls = len(mantle.state()["calls"])
    run = mantle.rollback(release, *arguments)
    assert run.lines[-2:] == [
        f"Release {previous} serves already; nothing was changed.",
        f"done: release {previous} serves again",
    ]
    assert mantle.links() == data
    for call in run.state["calls"][calls:]:
        assert call[:2] != ["systemctl", "stop"] and call[:2] != ["systemctl", "start"]


def test_a_rollback_given_again_after_a_failed_start(tmp_path: Path):
    mantle = make(tmp_path, "second")
    run = mantle.rollback(SECOND, "--with-data", start_faults=["fail"])
    assert (
        run.last == f"failed: release {FIRST} did not come up: look at nzgd_map.service"
    )
    assert mantle.links() == {"current": OLD, "previous": NEW}
    # Its unit is installed, and it does not serve: the rollback goes on, on
    # the same data, and does not say that release SECOND is stopped.
    run = mantle.rollback(SECOND, "--with-data")
    assert run.last == f"done: release {FIRST} serves again"
    assert f"Stopping release {SECOND}" not in run.output
    assert mantle.links() == {"current": OLD, "previous": NEW}
    assert run.state["mount"] == str(mantle.data / OLD)


def test_a_rollback_with_data_where_the_previous_release_serves_other_data(
    tmp_path: Path,
):
    mantle = make(tmp_path, "second")
    # Rolled back without its data first: release FIRST serves NEW.
    assert mantle.rollback(SECOND).last == f"done: release {FIRST} serves again"
    assert mantle.links() == {"current": NEW, "previous": OLD}
    run = mantle.rollback(SECOND, "--with-data")
    assert run.last == f"done: release {FIRST} serves again"
    # It says that the site goes down, and does not say that it was down.
    assert (
        f"Stopping release {FIRST}, which serves {NEW}; "
        f"the site is down until it is up on {OLD}." in run.lines
    )
    assert "does not serve" not in run.output
    assert mantle.links() == {"current": OLD, "previous": NEW}
    assert run.state["mount"] == str(mantle.data / OLD)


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


# ========================================================= automatic updates


def timer_calls(run: Run) -> list[list[str]]:
    """What systemctl was asked of the timer of automatic updates."""
    return [call for call in run.calls("systemctl") if call[-1:] == [TIMER]]


def last_poll(run: Run) -> int:
    """The index of the last question whether the site, or its container, is up."""
    return max(
        index
        for index, call in enumerate(run.state["calls"])
        if call[0] == "curl"
        or (call[0] == "sudo" and call[6:8] == ["container", "inspect"])
    )


def command_of(mantle: Mantle) -> str:
    """What the app's auto-update command names."""
    return os.readlink(mantle.base / "auto-update")


def auto_units(mantle: Mantle) -> dict[str, tuple[bytes, int]]:
    """The units of automatic updates that are installed, with their times."""
    return {
        path.name: (path.read_bytes(), path.stat().st_mtime_ns)
        for path in [mantle.service_unit, mantle.timer_unit]
    }


def test_the_move_puts_the_units_the_state_folder_and_the_link_in_place(
    moved: Moved,
):
    mantle, run = moved.mantle, moved.run
    release = mantle.base / "releases" / FIRST
    for path in [mantle.service_unit, mantle.timer_unit]:
        assert path.read_bytes() == (release / path.name).read_bytes()
        assert path.stat().st_mode & 0o777 == 0o644
        assert mantle.owner(path) == "root:root"
    state = mantle.base / "auto-update-state"
    assert state.stat().st_mode & 0o777 == 0o755
    assert mantle.owner(state) == "root:root"
    assert list(state.iterdir()) == []
    link = mantle.base / "auto-update"
    assert os.readlink(link) == f"releases/{FIRST}/auto-update.sh"
    # The timer is left off: only a person switches it on.
    assert not run.state["timer_enabled"]
    assert timer_calls(run) == [["is-enabled", "--quiet", TIMER]]
    assert run.lines.count(off(mantle.base)) == 1
    assert run.lines.index(off(mantle.base)) < run.lines.index(UNUSED)

    # All of it once the new release serves: the folder, the link, then the
    # check of both units in one call, and their installation.
    made = position(run, installs(state), last_poll(run))
    linked = position(
        run,
        lambda call: call[0] == "ln" and call[-1].endswith(".auto-update.new"),
        made,
    )
    verify = ["systemd-analyze", "verify", str(release / SERVICE), str(release / TIMER)]
    checked = position(run, lambda call: call == verify, linked)
    service = position(run, installs(mantle.service_unit), checked)
    timer = position(run, installs(mantle.timer_unit), checked)
    reload = position(run, systemctl("daemon-reload"), max(service, timer))
    position(run, lambda call: call[1:3] == ["is-enabled", "--quiet"], reload)
    assert run.calls("systemctl").count(["daemon-reload"]) == 2


@pytest.mark.parametrize("units", ["the same", "older"])
def test_an_install_leaves_a_timer_that_is_on_on(tmp_path: Path, units: str):
    mantle = make(tmp_path, "first")
    if units == "older":
        mantle.timer_unit.write_text(mantle.timer_unit.read_text() + "# older\n")
    run = mantle.install("--update", timer_enabled=True)
    assert run.returncode == 0, run.output
    assert run.last == done(SECOND, OLD, OLD_BUILD)
    assert run.state["timer_enabled"]
    assert timer_calls(run) == [["is-enabled", "--quiet", TIMER]]
    assert run.lines.count(ON) == 1 and off(mantle.base) not in run.lines
    release = mantle.base / "releases" / SECOND
    assert command_of(mantle) == f"releases/{SECOND}/auto-update.sh"
    for path in [mantle.service_unit, mantle.timer_unit]:
        assert path.read_bytes() == (release / path.name).read_bytes()
    # A unit that is there already, and the same, is left alone.
    targets = [str(mantle.service_unit), str(mantle.timer_unit)]
    installed = [call[-1] for call in run.calls("install") if call[-1] in targets]
    reloads = run.calls("systemctl").count(["daemon-reload"])
    if units == "the same":
        assert installed == [] and reloads == 1
    else:
        assert installed == [str(mantle.timer_unit)] and reloads == 2


@pytest.mark.parametrize("fault", ["refused", "not written"])
def test_units_that_cannot_be_installed_do_not_fail_the_install(
    tmp_path: Path, fault: str
):
    mantle = make(tmp_path, "old")
    options = {}
    if fault == "refused":
        options["refused_units"] = [TIMER]
        line = NOT_VERIFIED
    else:
        # A folder in the place of the timer's unit, with a folder of the same
        # name in it: install can write neither.
        (mantle.timer_unit / TIMER).mkdir(parents=True)
        line = f"{mantle.timer_unit} could not be installed."
    run = mantle.install("--update", "--data", str(mantle.source), **options)
    assert run.returncode == 0, run.output
    assert run.last == done(FIRST, SOURCE_VERSION, NEW_BUILD)
    assert run.lines.count(line) == 1
    # The line of the failure stands in the place of the one that says on or off.
    assert not [line for line in run.lines if line.startswith("Automatic updates")]
    assert not timer_calls(run)
    assert command_of(mantle) == f"releases/{FIRST}/auto-update.sh"
    assert (mantle.base / "auto-update-state").is_dir()
    reloads = run.calls("systemctl").count(["daemon-reload"])
    if fault == "refused":
        assert not mantle.service_unit.exists() and reloads == 1
    else:
        release = mantle.base / "releases" / FIRST
        assert mantle.service_unit.read_bytes() == (release / SERVICE).read_bytes()
        assert reloads == 2


def test_a_link_that_cannot_be_made_installs_no_units(tmp_path: Path):
    # Release FIRST has automatic updates; the link to SECOND's command cannot
    # be made (a folder with a file in it where its new name is made), so the
    # link to FIRST's stays. Neither the check of the units nor the hint may
    # then pass for SECOND's.
    mantle = make(tmp_path, "first")
    mantle.timer_unit.write_text(mantle.timer_unit.read_text() + "# older\n")
    (mantle.base / ".auto-update.new").mkdir()
    (mantle.base / ".auto-update.new" / "kept").write_text("x\n")
    units = auto_units(mantle)
    run = mantle.install("--update", timer_enabled=True)
    assert run.returncode == 0, run.output
    assert run.last == done(SECOND, OLD, OLD_BUILD)
    line = (
        f"{mantle.base}/auto-update could not be made a link to this release's "
        "auto-update.sh."
    )
    assert run.lines.count(line) == 1
    # The line of the failure stands in the place of the one that says on or off.
    assert not [line for line in run.lines if line.startswith("Automatic updates")]
    assert command_of(mantle) == f"releases/{FIRST}/auto-update.sh"
    assert auto_units(mantle) == units
    assert [call[1:] for call in run.calls("systemd-analyze")] == [
        [str(mantle.base / "releases" / SECOND / "nzgd_map.service")]
    ]
    assert run.state["timer_enabled"] and not timer_calls(run)


def test_an_install_that_fails_leaves_automatic_updates_as_they_were(tmp_path: Path):
    mantle = make(tmp_path, "first")
    mantle.timer_unit.write_text(mantle.timer_unit.read_text() + "# older\n")
    before = auto_units(mantle), tree(mantle.base / "auto-update-state")
    run = mantle.install(
        "--update",
        "--data",
        str(mantle.source),
        start_faults=["fail"],
        timer_enabled=True,
    )
    assert run.last == back(SECOND, FIRST)
    assert command_of(mantle) == f"releases/{FIRST}/auto-update.sh"
    assert (auto_units(mantle), tree(mantle.base / "auto-update-state")) == before
    assert run.state["timer_enabled"] and not timer_calls(run)
    assert [call[1:] for call in run.calls("systemd-analyze")] == [
        [str(mantle.base / "releases" / SECOND / "nzgd_map.service")]
    ]


@pytest.mark.parametrize(
    "name, value",
    [
        ("NZGD_MAP_BOT_FOLDER", "geotech_bot"),
        ("NZGD_MAP_BOT_GEX", "/mnt/new_data/geotech_bot/g*x"),
        ("NZGD_MAP_BOT_TOML", "/mnt/new_data/geotech_bot/caf\u00e9.toml"),
        ("NZGD_MAP_BOT_GROUP", "Geotech"),
        ("NZGD_MAP_BOT_GROUP", ""),
        ("NZGD_MAP_BOT_GROUP", None),
    ],
)
def test_settings_of_the_bot_of_a_wrong_form_are_refused_before_anything(
    tmp_path: Path, name: str, value: str | None
):
    mantle = make(tmp_path, "first")
    env = mantle.stage / "deployment.env"
    line = "" if value is None else f"{name}={value}\n"
    text, count = re.subn(rf"^{name}=.*\n", line, env.read_text(), flags=re.MULTILINE)
    assert count == 1
    env.write_text(text)
    mantle.write_sums()
    before = tree(mantle.base), tree(mantle.unit.parent)
    run = mantle.install("--update", "--data", str(mantle.source))
    assert run.lines[-2:] == [SETTINGS, STEP_FAILED]
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)
    assert (tree(mantle.base), tree(mantle.unit.parent)) == before
    assert not run.calls("sudo")


@pytest.mark.parametrize("name", ["auto-update.sh", "slack_post.py", SERVICE, TIMER])
def test_a_bundle_without_a_file_of_automatic_updates_is_refused(
    tmp_path: Path, name: str
):
    mantle = make(tmp_path, "first")
    (mantle.stage / name).unlink()
    mantle.write_sums()
    before = tree(mantle.base)
    run = mantle.install("--update")
    assert run.lines[-2:] == [f"SHA256SUMS has no line for {name}.", STEP_FAILED]
    assert_untouched(mantle, run, mantle.unit_of(FIRST), FIRST_IMAGE)
    assert tree(mantle.base) == before


def test_a_rollback_to_a_release_with_automatic_updates_links_its_command(
    tmp_path: Path,
):
    mantle = make(tmp_path, "second")
    mantle.record("ln")
    units = auto_units(mantle)
    run = mantle.rollback(SECOND, timer_enabled=True)
    assert run.returncode == 0, run.output
    assert run.lines[-2:] == [RETAINED, f"done: release {FIRST} serves again"]
    assert off_now(FIRST) not in run.lines
    assert command_of(mantle) == f"releases/{FIRST}/auto-update.sh"
    linked = position(
        run, lambda call: call[0] == "ln" and call[-1].endswith(".auto-update.new")
    )
    assert linked > last_poll(run)
    # The units are the same in every release: they stay, and the timer on.
    assert auto_units(mantle) == units
    assert run.state["timer_enabled"] and not timer_calls(run)
    assert run.calls("systemctl").count(["daemon-reload"]) == 1


@pytest.mark.parametrize("runs", ["second", "first"])
def test_a_rollback_to_a_release_without_automatic_updates_switches_them_off(
    tmp_path: Path, runs: str
):
    mantle = make(tmp_path, runs)
    release, previous = (SECOND, FIRST) if runs == "second" else (FIRST, OLD_RELEASE)
    if runs == "second":
        # Release FIRST was made before automatic updates.
        (mantle.base / "releases" / FIRST / "auto-update.sh").unlink()
    secret = mantle.base / "secret"
    secret.mkdir(mode=0o700)
    (secret / "slack_webhook").write_text(ADDRESS + "\n")
    state = mantle.base / "auto-update-state"
    (state / "seen").write_text(NEW + "\n")
    kept = tree(secret), tree(state)
    mantle.record("rm")
    run = mantle.rollback(release, timer_enabled=True)
    assert run.returncode == 0, run.output
    # Said, on standard output, once the units and the link are gone; no
    # message goes to Slack: the rollback does not call auto-update.
    assert run.lines[-3:] == [
        off_now(previous),
        RETAINED,
        f"done: release {previous} serves again",
    ]
    assert run.state["posted"] == [] and not run.calls("setpriv")
    assert not run.state["timer_enabled"]
    link = mantle.base / "auto-update"
    for path in [mantle.service_unit, mantle.timer_unit, link]:
        assert not path.exists() and not path.is_symlink(), path
    assert (tree(secret), tree(state)) == kept
    # Once the previous release serves: the timer off first, then the units,
    # the reload, and the link last.
    switched = position(
        run, lambda call: call == ["systemctl", "disable", "--now", TIMER]
    )
    assert switched > last_poll(run)
    removed = [
        position(run, lambda call, path=path: call[:1] + call[-1:] == ["rm", path])
        for path in [str(mantle.timer_unit), str(mantle.service_unit)]
    ]
    assert min(removed) > switched
    reload = position(run, systemctl("daemon-reload"), max(removed))
    position(run, lambda call: call[:1] + call[-1:] == ["rm", str(link)], reload)
    assert timer_calls(run) == [["disable", "--now", TIMER]]


def test_a_rollback_that_finds_the_previous_release_up_switches_the_timer_off(
    tmp_path: Path,
):
    mantle = make(tmp_path, "second")
    (mantle.base / "releases" / FIRST / "auto-update.sh").unlink()
    run = mantle.rollback(SECOND, start_faults=["fail"], timer_enabled=True)
    assert (
        run.last == f"failed: release {FIRST} did not come up: look at nzgd_map.service"
    )
    # Nothing of automatic updates is touched before release FIRST serves.
    assert run.state["timer_enabled"] and mantle.timer_unit.exists()
    assert command_of(mantle) == f"releases/{SECOND}/auto-update.sh"
    # Release FIRST comes up by itself; the rollback, given again, finds it up.
    mantle.execute([str(mantle.bin / "systemctl"), "start", "nzgd_map.service"])
    run = mantle.rollback(SECOND)
    assert run.lines[-3:] == [
        off_now(FIRST),
        f"Release {FIRST} serves already; only automatic updates were switched off.",
        f"done: release {FIRST} serves again",
    ]
    assert not run.state["timer_enabled"]
    for path in [mantle.service_unit, mantle.timer_unit, mantle.base / "auto-update"]:
        assert not path.exists() and not path.is_symlink(), path
    # Given once more, there is nothing left to switch off.
    calls = len(mantle.state()["calls"])
    run = mantle.rollback(SECOND)
    assert run.lines[-2:] == [
        f"Release {FIRST} serves already; nothing was changed.",
        f"done: release {FIRST} serves again",
    ]
    assert off_now(FIRST) not in run.lines
    for call in run.state["calls"][calls:]:
        assert call[:1] != ["systemctl"] or call[1:] in [
            ["show", "nzgd_map.service", "-p", "DropInPaths", "--value"],
            ["is-active", "--quiet", "nzgd_map.service"],
        ]
