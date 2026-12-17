"""Run update-data on a made-up base folder, with stand-ins for the server.

The scripts run from a copy of a release folder under ``tmp_path``. Their
``PATH`` holds only the stand-ins below and links to harmless real commands,
so that a command without a stand-in fails as "not found" and never reaches
this computer's systemd or Docker. The stand-in service "serves" the folder
that ``data/current`` named at its last start; the stand-in ``docker run``
runs the app's own ``check_data`` on the folder it is given.
"""

import hashlib
import json
import os
import shutil
import signal
import subprocess
import sys
import time
from dataclasses import dataclass
from pathlib import Path

import pytest
from builders import make_data_dir

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="update-data uses POSIX shell tools.",
)
REPOSITORY = Path(__file__).resolve().parents[1]
MANTLE = REPOSITORY / "docker/mantle"
TEMPLATE_BASE = "/mnt/new_data/web_apps/nzgd_map"
RELEASE_ID = "20261201"
IMAGE_ID = "sha256:" + "c" * 64
STATIONS = "geoNet_stats+2023-06-28.ll"
FILES = ["curated.db", "site_context.db", "vs30_estimates.db"]

# Versions of the data: a folder's name and the build id in its databases.
ANCIENT, ANCIENT_BUILD = "2026-10-01_gex-0.7.0", "2026-10-01T00:00:00Z-ancient1"
EARLIER, EARLIER_BUILD = "2026-11-01_gex-0.8.0", "2026-11-01T00:00:00Z-earlier2"
OLD, OLD_BUILD = "2026-12-01_gex-0.9.0", "2026-12-01T00:00:00Z-old0003"
NEW, NEW_BUILD = "2027-01-09_gex-1.0.0", "2027-01-09T01:02:03Z-new0004"

# The real commands the scripts may use. Each is harmless here: it works on
# the files under tmp_path that the scripts name.
REAL_COMMANDS = [
    "basename",
    "bash",
    "chmod",
    "cmp",
    "cp",
    "dirname",
    "flock",
    "ln",
    "mktemp",
    "mv",
    "python3",
    "readlink",
    "realpath",
    "rm",
    "sha256sum",
]
# The commands that would reach the server: never the real ones. The scripts
# reach Docker only through sudo, so a bare "docker" is not found.
STAND_INS = [
    "chown",
    "curl",
    "hostname",
    "id",
    "journalctl",
    "sleep",
    "sudo",
    "systemctl",
]

DONE = f"done: the site serves {NEW} (build {NEW_BUILD}); before it served {OLD}"
PUT_BACK = f"failed: the site did not come up on {NEW}; it serves {OLD} again"
NOT_BACK = (
    f"failed: the site did not come up on {NEW}, and not on {OLD} either: "
    "look at nzgd_map.service"
)
INTERRUPTED = "refused: interrupted; nothing was changed"
INTERRUPTED_BACK = f"failed: interrupted; the site serves {OLD} again"
INTERRUPTED_NOT_BACK = (
    f"failed: interrupted, and the site did not come up on {OLD}: "
    "look at nzgd_map.service"
)
JOURNAL = "(the stand-in journal of nzgd_map.service)"
OLDER = "These older folders are no longer used and may be removed by hand:"

STAND_IN = """\
import fcntl
import json
import os
import sqlite3
import subprocess
import sys
import time
from pathlib import Path

STATE = Path(os.environ["NZGD_UPDATE_TEST_STATE"])
OTHER_IMAGE = "sha256:" + "e" * 64
OTHER_BUILD = "2099-01-01T00:00:00Z-another"
CHECK = [
    "run", "--rm", "--pull", "never", "--network", "none", "--user", "65534:33",
    "--mount", None, "--entrypoint", "python", None,
    "-m", "geotech_data_explorer.check_data", "/data", "--render",
]
MOUNTS = '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}'
command = Path(sys.argv[0]).name
args = sys.argv[1:]


def change(update):
    # Two runs can call stand-ins at once: one change of the state at a time.
    with open(f"{STATE}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        state = json.loads(STATE.read_text())
        result = update(state)
        STATE.write_text(json.dumps(state))
    return result


def record(state):
    state["calls"].append([command, *args])
    return state


def unexpected():
    change(lambda state: state["unexpected"].append([command, *args]))
    print(f"stand-in {command}: unexpected call {args}", file=sys.stderr)
    sys.exit(99)


def build_of(folder):
    uri = Path(folder, "curated.db").resolve().as_uri() + "?mode=ro&immutable=1"
    connection = sqlite3.connect(uri, uri=True)
    try:
        return connection.execute("SELECT build_id FROM build_info").fetchone()[0]
    finally:
        connection.close()


def wait_if_asked(name):
    # Where the test asked the N-th call of NAME to wait, make blocked-NAME-N
    # and wait for the test to make go-NAME-N.
    def count(state):
        state["started"][name] = state["started"].get(name, 0) + 1
        number = state["started"][name]
        return number if number in state["block"].get(name, []) else None

    number = change(count)
    if number is None:
        return
    (STATE.parent / f"blocked-{name}-{number}").touch()
    deadline = time.monotonic() + 20
    while not (STATE.parent / f"go-{name}-{number}").exists():
        if time.monotonic() > deadline:
            sys.exit(f"stand-in {name}: nobody let call {number} go on")
        time.sleep(0.005)


def check(state, args):
    if len(args) != len(CHECK) or any(
        expected is not None and expected != given
        for expected, given in zip(CHECK, args)
    ):
        unexpected()
    mount, image = args[9], args[12]
    head, tail = "type=bind,source=", ",target=/data,readonly"
    if not (mount.startswith(head) and mount.endswith(tail)) or image != state["image"]:
        unexpected()
    folder = mount[len(head):-len(tail)]
    change(lambda state: state["checked"].append(folder))
    wait_if_asked("check")
    if state["check"] == "cannot run":
        print("docker: Error response from daemon: the stand-in cannot start it.",
              file=sys.stderr)
        sys.exit(125)
    if state["check"] == "ok":
        print(f"ok: build {build_of(folder)} (a stand-in's answer)")
        return
    done = subprocess.run(
        [state["python"], "-m", "geotech_data_explorer.check_data", folder, "--render"],
        capture_output=True,
        text=True,
        env={**os.environ, "PYTHONPATH": state["repository"]},
        cwd=state["repository"],
        check=False,
    )
    # In the container the folder is /data.
    sys.stdout.write(done.stdout.replace(folder, "/data"))
    sys.stderr.write(done.stderr.replace(folder, "/data"))
    sys.exit(done.returncode)


def inspect(state, form):
    if not state["active"]:
        print("Error: No such container: nzgd_map.service", file=sys.stderr)
        sys.exit(1)
    if form == "{{.Image}} {{.State.Status}} {{.State.Health.Status}}":
        def poll(state):
            if state["starting_polls"]:
                state["starting_polls"] -= 1
                return "starting"
            return state["health"]
        print(f"{state['running_image']} running {change(poll)}")
    elif form == MOUNTS:
        print(state["mount"])
    else:
        unexpected()


def restart(state):
    link = Path(state["base"], "data", "current")
    state["restarts"].append(os.readlink(link) if link.is_symlink() else None)
    fault = state["start_faults"].pop(0) if state["start_faults"] else "none"
    if state["every_start_fails"]:
        fault = "fail"
    folder = os.path.realpath(link)
    if fault == "fail" or not os.path.isdir(folder):
        state["active"] = False
        return 1
    state["active"] = True
    state["health"] = "unhealthy" if fault == "unhealthy" else "healthy"
    state["running_image"] = OTHER_IMAGE if fault == "other image" else state["image"]
    state["starting_polls"] = 2 if fault == "slow" else 0
    if fault != "stale mount":
        state["mount"] = folder
    state["build"] = OTHER_BUILD if fault == "other build" else build_of(state["mount"])
    return 0


def copy(state, source, target):
    wait_if_asked("cp")
    data = Path(source).read_bytes()
    if state["cp"] == "half":
        Path(target).write_bytes(data[: len(data) // 2])
        print(f"cp: error writing '{target}': No space left on device", file=sys.stderr)
        sys.exit(1)
    if state["cp"] == "damage" and Path(source).name == "curated.db":
        # A page of zeros in the middle: SQLite's own check finds it.
        middle = len(data) // 2 // 4096 * 4096
        data = data[:middle] + bytes(4096) + data[middle + 4096:]
    Path(target).write_bytes(data)


state = change(record)
docker = ["-u", "nzgd_map", "docker", "--host", "unix:///run/user/1010/docker.sock"]
if command == "id" and args == ["-u"]:
    print(state["uid"])
elif command == "hostname" and args == ["-s"]:
    print(state["hostname"])
elif command == "sudo" and args[:5] == docker and args[5:6] == ["run"]:
    check(state, args[5:])
elif command == "sudo" and args[:5] == docker and args[5:8] == [
    "container", "inspect", "--format"
] and args[9:] == ["nzgd_map.service"]:
    inspect(state, args[8])
elif command == "systemctl" and args == ["restart", "nzgd_map.service"]:
    wait_if_asked("restart")
    if change(restart):
        print("Job for nzgd_map.service failed.", file=sys.stderr)
        sys.exit(1)
elif command == "systemctl" and args == ["reset-failed", "nzgd_map.service"]:
    pass
elif command == "systemctl" and args == ["is-active", "--quiet", "nzgd_map.service"]:
    sys.exit(0 if state["active"] else 3)
elif command == "curl" and args[-1:] == ["http://127.0.0.1:7777/nzgd/health"]:
    if not state["active"]:
        print("curl: (7) Failed to connect to 127.0.0.1 port 7777", file=sys.stderr)
        sys.exit(7)
    print(json.dumps({"status": "ok", "build_id": state["build"]}))
elif command == "journalctl" and args == [
    "-u", "nzgd_map.service", "-n", "40", "--no-pager"
]:
    link = Path(state["base"], "data", "current")
    change(lambda state: state["journal_saw"].append(os.readlink(link)))
    print("(the stand-in journal of nzgd_map.service)")
elif command == "chown" and args[:2] == ["--", "root:root"]:
    pass
elif command == "sleep":
    pass
elif command in state["pass_through"]:
    # Recorded above; the real command does the work.
    os.execv(state["pass_through"][command], [command, *args])
elif command == "cp" and len(args) == 3 and args[0] == "--":
    copy(state, args[1], args[2])
else:
    unexpected()
"""


def make_version(folder: Path, build_id: str, **stamps: object) -> Path:
    """Make a folder of made-up databases that are all of one build."""
    return make_data_dir(
        folder,
        curated_build_id=build_id,
        context_build_id=build_id,
        vs30_build_id=build_id,
        vs30_curated_build_id=build_id,
        **stamps,
    )


def snapshot(folder: Path) -> dict[str, tuple[int, int, int]]:
    """Each entry of a folder (and the folder) with its mode, size and time."""
    entries = {".": folder.stat()}
    entries.update({path.name: path.stat() for path in folder.iterdir()})
    return {
        name: (found.st_mode, found.st_size, found.st_mtime_ns)
        for name, found in entries.items()
    }


@dataclass
class Run:
    """What a run of the script said and did."""

    returncode: int
    output: str
    state: dict

    @property
    def lines(self) -> list[str]:
        return self.output.splitlines()

    @property
    def last(self) -> str:
        return self.lines[-1] if self.lines else ""

    def calls(self, command: str) -> list[list[str]]:
        return [call[1:] for call in self.state["calls"] if call[0] == command]

    def restarts(self) -> int:
        return self.calls("systemctl").count(["restart", "nzgd_map.service"])


class Site:
    """A base folder as Mantle has it, a release, the source and the stand-ins."""

    def __init__(self, tmp_path: Path) -> None:
        self.folder = tmp_path.resolve()
        self.base = self.folder / "base"
        self.data = self.base / "data"
        self.data.mkdir(parents=True)
        for name, build in [(EARLIER, EARLIER_BUILD), (OLD, OLD_BUILD)]:
            make_version(self.data / name, build)
        (self.data / "current").symlink_to(OLD)
        (self.data / "previous").symlink_to(EARLIER)
        (self.data / STATIONS).write_text("172.63 -43.53 STATION\n")
        self.source = make_version(self.folder / "upload" / NEW, NEW_BUILD)
        self.unit = self.folder / "unit" / "nzgd_map.service"
        self.release = self.base / "releases" / RELEASE_ID
        self.make_release()
        self.bin = self.folder / "bin"
        self.make_bin()
        self.state_path = self.folder / "state.json"
        self.state_path.write_text(
            json.dumps(
                {
                    "calls": [],
                    "unexpected": [],
                    "uid": "0",
                    "hostname": "mantle",
                    "base": str(self.base),
                    "image": IMAGE_ID,
                    "python": sys.executable,
                    "repository": str(REPOSITORY),
                    "active": True,
                    "health": "healthy",
                    "running_image": IMAGE_ID,
                    "mount": str(self.data / OLD),
                    "build": OLD_BUILD,
                    "starting_polls": 0,
                    "start_faults": [],
                    "every_start_fails": False,
                    "restarts": [],
                    "checked": [],
                    "check": "ok",
                    "cp": "copy",
                    "block": {},
                    "started": {},
                    "pass_through": {},
                    "journal_saw": [],
                }
            )
        )

    def make_release(self) -> None:
        """Copy the scripts into a release folder, with the server's paths replaced."""
        self.release.mkdir(parents=True)
        replaced = {
            "/etc/systemd/system/nzgd_map.service": str(self.unit),
            "/usr/bin/docker": "docker",
        }
        seen = set()
        for name in ["update-data.sh", "data-lib.sh"]:
            text = (MANTLE / name).read_text()
            for old, new in replaced.items():
                seen.update([old] if old in text else [])
                text = text.replace(old, new)
            (self.release / name).write_text(text)
            (self.release / name).chmod(0o755)
        assert seen == set(replaced), "a path the tests replace is not in the scripts"
        values = {
            "@RELEASE_ID@": RELEASE_ID,
            "@IMAGE_ID@": IMAGE_ID,
            "@PREVIOUS_RELEASE_ID@": "20261006",
            "@PREVIOUS_IMAGE_ID@": "sha256:" + "d" * 64,
            "@PREVIOUS_BASE@": str(self.base),
            TEMPLATE_BASE: str(self.base),
        }
        for name in ["deployment.env", "nzgd_map.service"]:
            text = (MANTLE / "release-template" / name).read_text()
            for old, new in values.items():
                text = text.replace(old, new)
            (self.release / name).write_text(text)
        self.unit.parent.mkdir()
        shutil.copy(self.release / "nzgd_map.service", self.unit)
        (self.base / "update-data").symlink_to(f"releases/{RELEASE_ID}/update-data.sh")

    def make_bin(self) -> None:
        """Put the stand-ins and the links to the real commands in one folder."""
        self.bin.mkdir()
        for name in REAL_COMMANDS:
            found = shutil.which(name, path="/usr/bin:/bin")
            assert found, f"{name} is not on this computer"
            (self.bin / name).symlink_to(found)
        for name in STAND_INS:
            self.stand_in(name)

    def stand_in(self, name: str) -> None:
        """Put the stand-in in the place of a command."""
        path = self.bin / name
        path.unlink(missing_ok=True)
        path.write_text(f"#!{sys.executable} -S\n" + STAND_IN)
        path.chmod(0o755)

    def record(self, name: str) -> None:
        """Record the calls of a real command, which still does the work."""
        found = os.readlink(self.bin / name)
        self.stand_in(name)
        state = self.state()
        self.set(pass_through={**state["pass_through"], name: found})

    def set(self, **options: object) -> None:
        state = json.loads(self.state_path.read_text())
        state.update(options)
        self.state_path.write_text(json.dumps(state))

    def state(self) -> dict:
        return json.loads(self.state_path.read_text())

    def environment(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return {
            "PATH": str(self.bin),
            "NZGD_UPDATE_TEST_STATE": str(self.state_path),
            **(extra or {}),
        }

    def command(self, arguments: tuple[str, ...]) -> list[str]:
        return [str(self.base / "update-data"), *arguments]

    def run(
        self,
        *arguments: str,
        cwd: Path | None = None,
        extra: dict[str, str] | None = None,
        **options: object,
    ) -> Run:
        """Run update-data to its end; its output is standard output and error."""
        self.set(**options)
        done = subprocess.run(
            self.command(arguments),
            env=self.environment(extra),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
            check=False,
            cwd=cwd or self.folder,
        )
        return self.result(done.returncode, done.stdout)

    def result(self, returncode: int, output: str) -> Run:
        run = Run(returncode, output, self.state())
        assert "command not found" not in output, output
        assert not run.state["unexpected"], run.state["unexpected"]
        return run

    def start(self, *arguments: str, **options: object) -> subprocess.Popen:
        """Start update-data in a session of its own, as a terminal would."""
        self.set(**options)
        return subprocess.Popen(
            self.command(arguments),
            env=self.environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=self.folder,
            start_new_session=True,
        )

    def finish(self, process: subprocess.Popen) -> Run:
        output, _ = process.communicate(timeout=60)
        return self.result(process.returncode, output)

    def wait_until_blocked(
        self, name: str, process: subprocess.Popen, number: int = 1
    ) -> None:
        deadline = time.monotonic() + 20
        while not (self.folder / f"blocked-{name}-{number}").exists():
            if process.poll() is not None:
                pytest.fail(f"the script ended first: {process.communicate()[0]}")
            assert time.monotonic() < deadline, f"{name} {number} never began"
            time.sleep(0.005)

    def release_block(self, name: str, number: int = 1) -> None:
        (self.folder / f"go-{name}-{number}").touch()

    def links(self) -> dict[str, str | None]:
        return {
            name: os.readlink(self.data / name)
            if (self.data / name).is_symlink()
            else None
            for name in ["current", "previous"]
        }

    def leftovers(self) -> list[str]:
        return sorted(path.name for path in self.data.glob(".incoming.*"))

    def write_sums(self, lines: list[str]) -> None:
        (self.source / "SHA256SUMS.txt").write_text("\n".join(lines) + "\n")

    def sum_line(self, name: str, form: str = "{sum}  {name}") -> str:
        digest = hashlib.sha256((self.source / name).read_bytes()).hexdigest()
        return form.format(sum=digest, name=name)


@pytest.fixture
def site(tmp_path: Path) -> Site:
    return Site(tmp_path)


def assert_nothing_changed(site: Site, run: Run) -> None:
    """The links are as they were, and the run left no folder of its own."""
    assert run.returncode != 0
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert sorted(path.name for path in site.data.iterdir()) == sorted(
        [EARLIER, OLD, "current", "previous", STATIONS, ".lock"]
    )
    assert run.restarts() == 0


# ------------------------------------------------------------------ all well


def test_the_good_path(site: Site):
    make_version(site.data / ANCIENT, ANCIENT_BUILD)
    # The source may be private to root: the copies must be readable by all.
    site.source.chmod(0o700)
    for name in FILES:
        (site.source / name).chmod(0o600)
    before = snapshot(site.source)
    (site.data / ".incoming.leftover").mkdir()
    (site.data / ".incoming.leftover" / "curated.db").write_text("half a copy")

    run = site.run(str(site.source))

    assert run.returncode == 0, run.output
    assert run.last == DONE
    assert run.lines[-4:-1] == [
        OLDER,
        str(site.data / ANCIENT),
        str(site.data / EARLIER),
    ]
    assert site.links() == {"current": NEW, "previous": OLD}
    version = site.data / NEW
    assert version.stat().st_mode & 0o777 == 0o755
    assert sorted(path.name for path in version.iterdir()) == FILES
    for name in FILES:
        assert (version / name).stat().st_mode & 0o777 == 0o644
        assert (version / name).read_bytes() == (site.source / name).read_bytes()
    assert run.calls("chown") and all(
        call[1] == "root:root" for call in run.calls("chown")
    )
    assert run.restarts() == 1
    assert site.state()["mount"] == str(version)
    assert site.state()["checked"] == [str(version)]
    assert any(line.startswith(f"ok: build {NEW_BUILD}") for line in run.lines)
    assert "SQLite checks each copy" in run.output
    assert not run.calls("journalctl")
    assert site.leftovers() == []
    assert snapshot(site.source) == before


def test_a_bot_version_keeps_its_name(site: Site):
    run = site.run(str(site.source))
    assert run.last == DONE
    assert (site.data / "2027-01-09_gex-1.0.0").is_dir()


@pytest.mark.parametrize(
    "build_id, version",
    [
        ("2026-12-11T10:58:11Z-cc80f21", "build-2026-12-11T105811Z-cc80f21"),
        (
            "2026-12-13T01:02:03Z-123456a1b2c3d4-v1.0.1",
            "build-2026-12-13T010203Z-123456a1b2c3d4-v1.0.1",
        ),
    ],
)
def test_another_folder_is_named_for_its_build(site: Site, build_id: str, version: str):
    source = make_version(site.folder / "elsewhere" / "databases", build_id)
    run = site.run(str(source))
    assert run.last == (
        f"done: the site serves {version} (build {build_id}); before it served {OLD}"
    )
    assert site.links() == {"current": version, "previous": OLD}


@pytest.mark.parametrize("given", ["a slash", "a relative path", "a link"])
def test_the_folder_may_be_given_with_a_slash_relative_or_through_a_link(
    site: Site, given: str
):
    latest = site.folder / "latest"
    latest.symlink_to(site.source)
    argument = {
        "a slash": f"{site.source}/",
        "a relative path": f"upload/{NEW}",
        "a link": "latest/",
    }[given]
    run = site.run(argument, cwd=site.folder)
    # The name comes from the folder the link leads to, not from the link.
    assert run.last == DONE
    assert site.links()["current"] == NEW


def test_a_link_is_renamed_over_the_old_one(site: Site):
    site.record("ln")
    site.record("mv")
    run = site.run(str(site.source))
    assert run.last == DONE
    # Each link is made under another name, so that the live one is never
    # missing, not even for a moment.
    made = [Path(call[-1]) for call in run.calls("ln")]
    assert made == [site.data / ".previous.new", site.data / ".current.new"]
    for name in ["previous", "current"]:
        new, link = str(site.data / f".{name}.new"), str(site.data / name)
        assert ["-T", "--", new, link] in run.calls("mv")
    assert site.links() == {"current": NEW, "previous": OLD}


def test_python_modules_in_the_current_folder_are_never_imported(site: Site):
    # sudo keeps the folder that a command is started from: nothing that lies
    # there may run as root.
    here = site.folder / "here"
    here.mkdir()
    for name in ["sqlite3", "json"]:
        (here / f"{name}.py").write_text('open(__file__ + ".imported", "w").close()\n')
    run = site.run(os.path.relpath(site.source, here), cwd=here)
    assert sorted(path.name for path in here.iterdir()) == ["json.py", "sqlite3.py"]
    assert run.last == DONE


def test_the_script_waits_while_the_container_starts(site: Site):
    run = site.run(str(site.source), start_faults=["slow"])
    assert run.last == DONE
    assert len(run.calls("sleep")) == 2


# --------------------------------------------------------------- refusals


@pytest.mark.parametrize("who", [{"uid": "1000"}, {"hostname": "hypocentre"}])
def test_it_runs_only_with_sudo_on_mantle(site: Site, who: dict[str, str]):
    run = site.run(str(site.source), **who)
    assert run.last == "refused: run this with sudo on Mantle"
    assert run.returncode != 0
    assert {call[0] for call in run.state["calls"]} <= {"id", "hostname"}
    assert not (site.data / ".lock").exists()


@pytest.mark.parametrize(
    "arguments", [[], ["SOURCE", "SOURCE"], ["--force"], ["--back", "SOURCE"], [""]]
)
def test_wrong_usage_is_refused(site: Site, arguments: list[str]):
    run = site.run(*[str(site.source) if a == "SOURCE" else a for a in arguments])
    assert (
        run.last == "refused: give the folder that holds the three databases, or --back"
    )
    assert run.returncode != 0
    assert not run.calls("systemctl") and not run.calls("sudo")


def test_a_release_that_does_not_run_is_refused(site: Site):
    site.unit.write_text(site.unit.read_text().replace(RELEASE_ID, "20261006"))
    run = site.run(str(site.source))
    assert run.last == (
        f"refused: release {RELEASE_ID} is not the one that runs; "
        "use the update-data of the release that does"
    )
    assert not run.calls("systemctl") and not run.calls("sudo")
    assert not (site.data / ".lock").exists()
    assert not (site.data / NEW).exists()


@pytest.mark.parametrize("current", ["none", "a link to nothing"])
def test_data_current_must_name_a_data_folder(site: Site, current: str):
    (site.data / "current").unlink()
    if current == "a link to nothing":
        (site.data / "current").symlink_to("2026-01-01_gex-0.1.0")
    run = site.run(str(site.source))
    assert run.last == (
        "refused: data/current does not name a data folder, "
        "so there would be nothing to go back to"
    )
    assert run.returncode != 0
    assert not (site.data / NEW).exists() and site.leftovers() == []
    assert not run.calls("sudo") and run.restarts() == 0
    assert site.links()["previous"] == EARLIER


def test_an_unforeseen_failure_before_the_switch_changes_nothing(site: Site):
    process = site.start(str(site.source), block={"check": [1]})
    site.wait_until_blocked("check", process)
    # Someone removes data/current by hand while the check runs: the script
    # cannot read the link it would put back, and stops before the switch.
    (site.data / "current").unlink()
    site.release_block("check")
    run = site.finish(process)
    assert run.last == (
        "refused: a step failed (see the lines above); nothing was changed"
    )
    assert run.returncode != 0
    assert not (site.data / NEW).exists() and site.leftovers() == []
    assert run.restarts() == 0
    assert site.links() == {"current": None, "previous": EARLIER}


def test_a_second_run_is_refused_while_one_works(site: Site):
    first = site.start(str(site.source), block={"check": [1]})
    site.wait_until_blocked("check", first)

    second = site.run(str(site.source))

    assert second.last == "refused: another update of the data is running"
    assert second.returncode != 0
    assert (site.data / NEW).is_dir()  # the first run's copy is left alone
    site.release_block("check")
    run = site.finish(first)
    assert run.last == DONE
    assert run.restarts() == 1


@pytest.mark.parametrize("missing", [*FILES, "the folder"])
def test_a_folder_without_the_three_files_is_refused(site: Site, missing: str):
    if missing == "the folder":
        shutil.rmtree(site.source)
    else:
        (site.source / missing).unlink()
    run = site.run(str(site.source))
    assert run.last == (
        f"refused: {site.source} does not hold curated.db, site_context.db "
        "and vs30_estimates.db"
    )
    assert_nothing_changed(site, run)


@pytest.mark.parametrize("inside", ["data/" + OLD, "data/current", "data"])
def test_a_folder_inside_the_data_folder_is_refused(site: Site, inside: str):
    run = site.run(str(site.base / inside))
    resolved = (site.base / inside).resolve()
    assert run.last == f"refused: {resolved} is already inside the app's data folder"
    assert_nothing_changed(site, run)


@pytest.mark.parametrize(
    "build_id", ["2026/12/11-x", "a build id", "2026-12-11T10:58:11Z-caf\u00e9", ""]
)
def test_a_build_id_that_cannot_name_a_folder_is_refused(site: Site, build_id: str):
    folder = site.folder / "elsewhere" / "databases"
    if build_id:
        make_version(folder, build_id)
    else:  # a curated.db that is not a database at all
        make_version(folder, NEW_BUILD)
        (folder / "curated.db").write_text("not a database")
    # In a locale of accented letters [A-Za-z] can match an accented letter.
    run = site.run(str(folder), extra={"LC_ALL": "en_US.UTF-8"})
    assert (
        run.last == f"refused: the build id of {folder} cannot be used as a folder name"
    )
    assert_nothing_changed(site, run)


def test_a_version_that_is_here_is_refused(site: Site):
    (site.data / NEW).mkdir()
    (site.data / NEW / "kept.txt").write_text("this folder is never written over")
    run = site.run(str(site.source))
    assert run.last == f"refused: a data folder named {NEW} is already here"
    assert run.returncode != 0
    assert [path.name for path in (site.data / NEW).iterdir()] == ["kept.txt"]
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not site.state()["checked"]
    assert site.leftovers() == []


# ---------------------------------------------------------- copy and sums


@pytest.mark.parametrize(
    "forms",
    [
        ["{sum}  {name}"] * 3,
        ["{sum} *{name}", "{sum}  ./{name}", "{sum}  {name}"],
    ],
)
def test_sums_are_checked_when_they_are_there(site: Site, forms: list[str]):
    lines = [site.sum_line(name, form) for name, form in zip(FILES, forms)]
    (site.source / "README.txt").write_text("What these files are.\n")
    site.write_sums([site.sum_line("README.txt"), *lines])
    run = site.run(str(site.source))
    assert run.last == DONE
    assert "SHA256SUMS.txt" in run.output
    assert "SQLite checks each copy" not in run.output


@pytest.mark.parametrize("fault", ["a sum differs", "a file has no line"])
def test_a_file_that_does_not_match_its_sum_is_refused(site: Site, fault: str):
    lines = [site.sum_line(name) for name in FILES]
    if fault == "a sum differs":
        lines[1] = "0" * 64 + "  site_context.db"
        refused = "site_context.db"
    else:
        lines.pop(2)
        refused = "vs30_estimates.db"
    site.write_sums(lines)
    run = site.run(str(site.source))
    assert run.last == f"refused: {refused} does not match SHA256SUMS.txt"
    assert_nothing_changed(site, run)


def test_sums_are_checked_on_the_copy(site: Site):
    site.write_sums([site.sum_line(name) for name in FILES])
    site.stand_in("cp")
    run = site.run(str(site.source), cp="damage")
    assert run.last == "refused: curated.db does not match SHA256SUMS.txt"
    assert_nothing_changed(site, run)


def test_a_copy_without_sums_is_checked_by_sqlite(site: Site):
    site.stand_in("cp")
    run = site.run(str(site.source), cp="damage")
    assert run.last == f"refused: the copy of {site.source} is not whole"
    assert "SQLite checks each copy" in run.output
    assert_nothing_changed(site, run)
    assert not site.state()["checked"]


def test_a_failed_copy_leaves_no_version(site: Site):
    site.stand_in("cp")
    run = site.run(str(site.source), cp="half")
    assert run.last == f"refused: the copy of {site.source} is not whole"
    assert "No space left on device" in run.output
    assert_nothing_changed(site, run)
    assert not site.state()["checked"]


def test_a_folder_of_that_name_made_during_the_copy_is_left_alone(site: Site):
    site.stand_in("cp")
    process = site.start(str(site.source), block={"cp": [1]})
    site.wait_until_blocked("cp", process)
    (site.data / NEW).mkdir()
    (site.data / NEW / "made-by-hand.txt").write_text("not the script's")
    site.release_block("cp")
    run = site.finish(process)
    assert run.last == f"refused: the copy of {site.source} is not whole"
    assert [path.name for path in (site.data / NEW).iterdir()] == ["made-by-hand.txt"]
    assert site.leftovers() == []
    assert run.restarts() == 0


def test_what_a_killed_run_left_is_removed(site: Site):
    for name in [".incoming.Ab3dEf9h", ".incoming.zz"]:
        (site.data / name).mkdir()
        (site.data / name / "curated.db").write_text("half a copy")
    run = site.run(str(site.source))
    assert run.last == DONE
    assert site.leftovers() == []


@pytest.mark.parametrize(
    "version, link", [(OLD, "current"), (EARLIER, "previous"), (ANCIENT, None)]
)
def test_discarding_keeps_a_folder_that_a_link_names(
    site: Site, version: str, link: str | None
):
    if version == ANCIENT:
        make_version(site.data / ANCIENT, ANCIENT_BUILD)
    script = (
        'data_base=$2; data_incoming=""; data_made=$2/data/$3; source "$1"; '
        'data_discard; echo "status $?"'
    )
    library = str(site.release / "data-lib.sh")
    done = subprocess.run(
        [
            str(site.bin / "bash"),
            "-c",
            script,
            "bash",
            library,
            str(site.base),
            version,
        ],
        env=site.environment(),
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )
    if link is None:  # a folder that no link names is removed
        assert (done.stdout, done.stderr) == ("status 0\n", "")
        assert not (site.data / version).exists()
    else:
        assert done.stdout == "status 1\n"
        assert done.stderr == f"{site.data / version} is kept: data/{link} names it.\n"
        assert (site.data / version / "curated.db").is_file()


# ------------------------------------------------------------ the app's check


def test_what_the_app_refuses_is_not_kept(site: Site):
    shutil.rmtree(site.source)
    make_version(site.source, NEW_BUILD, curated_schema_version=2)
    run = site.run(str(site.source), check="real")
    assert run.last == (
        "refused: /data/curated.db has schema version 2; this app reads version 3"
    )
    assert site.state()["checked"] == [str(site.data / NEW)]
    assert_nothing_changed(site, run)


def test_a_check_that_cannot_run_is_refused(site: Site):
    run = site.run(str(site.source), check="cannot run")
    assert run.lines[-2:] == [
        "docker: Error response from daemon: the stand-in cannot start it.",
        f"refused: the app's check of {NEW} could not be run",
    ]
    assert_nothing_changed(site, run)


# ------------------------------------------------- the site does not come up


@pytest.mark.parametrize("had_previous", [True, False])
def test_a_version_that_does_not_come_up_is_put_back(site: Site, had_previous: bool):
    if not had_previous:
        (site.data / "previous").unlink()
    run = site.run(str(site.source), start_faults=["fail"])
    assert run.last == PUT_BACK
    assert run.returncode != 0
    assert site.links() == {
        "current": OLD,
        "previous": EARLIER if had_previous else None,
    }
    assert not (site.data / NEW).exists()
    assert site.state()["restarts"] == [NEW, OLD]
    # systemd is told to forget the failure before the start that puts back.
    systemctl = run.calls("systemctl")
    second = len(systemctl) - 1 - systemctl[::-1].index(["restart", "nzgd_map.service"])
    assert systemctl[second - 1] == ["reset-failed", "nzgd_map.service"]
    assert site.state()["mount"] == str(site.data / OLD)
    # The links are back before anything is printed: systemd may restart the
    # service by itself at any moment.
    assert site.state()["journal_saw"] == [OLD]
    assert run.lines.index(JOURNAL) < len(run.lines) - 1


def test_another_build_answering_is_a_failure(site: Site):
    run = site.run(str(site.source), start_faults=["other build"])
    assert run.last == PUT_BACK
    assert "The site answers with build 2099-01-01T00:00:00Z-another" in run.output
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not (site.data / NEW).exists()
    assert site.state()["restarts"] == [NEW, OLD]


@pytest.mark.parametrize("fault", ["stale mount", "other image", "unhealthy"])
def test_a_container_that_is_not_the_new_one_is_a_failure(site: Site, fault: str):
    if fault == "stale mount":
        # Two folders can hold one build: then only the mount tells them apart.
        shutil.rmtree(site.source)
        make_version(site.source, OLD_BUILD)
    run = site.run(str(site.source), start_faults=[fault])
    assert run.last == PUT_BACK
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not (site.data / NEW).exists()
    assert site.state()["restarts"] == [NEW, OLD]


def test_a_failed_return_is_not_called_a_success(site: Site):
    run = site.run(str(site.source), every_start_fails=True)
    assert run.last == NOT_BACK
    assert run.returncode != 0
    assert not any(line.startswith("done:") for line in run.lines)
    # The links name the old data, and nothing is removed.
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert (site.data / NEW).is_dir()
    assert site.state()["restarts"] == [NEW, OLD]
    # The journal again, of the return this time, just before the last line.
    assert site.state()["journal_saw"] == [OLD, OLD]
    assert run.lines.count(JOURNAL) == 2 and run.lines[-2] == JOURNAL


# ----------------------------------------------------------------- --back


def test_going_back_swaps_the_links(site: Site):
    run = site.run("--back")
    assert run.returncode == 0, run.output
    assert run.last == f"done: the site serves {EARLIER} again (build {EARLIER_BUILD})"
    assert site.links() == {"current": EARLIER, "previous": OLD}
    assert site.state()["checked"] == [str(site.data / EARLIER)]
    assert run.restarts() == 1
    assert site.state()["mount"] == str(site.data / EARLIER)
    assert (site.data / OLD).is_dir() and (site.data / EARLIER).is_dir()


@pytest.mark.parametrize("previous", ["none", "a link to nothing"])
def test_going_back_needs_earlier_data(site: Site, previous: str):
    (site.data / "previous").unlink()
    if previous == "a link to nothing":
        (site.data / "previous").symlink_to("2026-01-01_gex-0.1.0")
    run = site.run("--back")
    assert run.last == "refused: there is no earlier data to go back to"
    assert run.returncode != 0
    assert run.restarts() == 0
    assert site.links()["current"] == OLD


def test_going_back_checks_the_earlier_data_first(site: Site):
    shutil.rmtree(site.data / EARLIER)
    make_version(site.data / EARLIER, EARLIER_BUILD, curated_schema_version=2)
    run = site.run("--back", check="real")
    assert run.last == (
        "refused: /data/curated.db has schema version 2; this app reads version 3"
    )
    assert_nothing_changed(site, run)


@pytest.mark.parametrize("every_start_fails", [False, True])
def test_a_failed_going_back_swaps_back(site: Site, every_start_fails: bool):
    run = site.run(
        "--back",
        start_faults=["fail"],
        every_start_fails=every_start_fails,
    )
    if every_start_fails:
        assert run.last == (
            f"failed: the site did not come up on {EARLIER}, and not on {OLD} "
            "either: look at nzgd_map.service"
        )
    else:
        assert run.last == (
            f"failed: the site did not come up on {EARLIER}; it serves {OLD} again"
        )
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert (site.data / OLD).is_dir() and (site.data / EARLIER).is_dir()
    assert site.state()["restarts"] == [EARLIER, OLD]
    assert site.state()["journal_saw"] == [OLD] * (2 if every_start_fails else 1)


# ------------------------------------------------------------ interruptions


@pytest.mark.parametrize("stage", ["cp", "check", "restart"])
@pytest.mark.parametrize(
    "how",
    [
        # A kill of the script alone: the step in hand ends first.
        ("SIGTERM", "the script"),
        # A lost connection: the terminal hangs up on every process of the run.
        ("SIGHUP", "the whole run"),
    ],
    ids=["SIGTERM to the script", "SIGHUP to the whole run"],
)
def test_an_interruption_puts_everything_back(
    site: Site, stage: str, how: tuple[str, str]
):
    name, whom = how
    if stage == "cp":
        site.stand_in("cp")
    process = site.start(str(site.source), block={stage: [1]})
    site.wait_until_blocked(stage, process)
    number = getattr(signal, name)
    if whom == "the script":
        os.kill(process.pid, number)
    else:
        os.killpg(process.pid, number)
    site.release_block(stage)
    run = site.finish(process)
    assert run.returncode == 128 + number
    if stage == "restart":
        assert run.last == INTERRUPTED_BACK
        assert not run.calls("journalctl")
        assert site.links() == {"current": OLD, "previous": EARLIER}
        assert not (site.data / NEW).exists()
        assert site.state()["restarts"][-1] == OLD
        assert site.state()["mount"] == str(site.data / OLD)
    else:
        assert run.last == INTERRUPTED
        assert_nothing_changed(site, run)
    assert site.leftovers() == []


def test_an_interruption_where_the_return_fails_too_says_so(site: Site):
    process = site.start(str(site.source), block={"restart": [1]})
    site.wait_until_blocked("restart", process)
    site.set(every_start_fails=True)
    os.killpg(process.pid, signal.SIGHUP)
    run = site.finish(process)
    assert run.last == INTERRUPTED_NOT_BACK
    assert run.returncode == 128 + signal.SIGHUP
    # The links name the old data, nothing is removed, and the journal of the
    # failed return is printed just before the last line.
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert (site.data / NEW).is_dir()
    assert site.state()["journal_saw"] == [OLD]
    assert run.lines[-2] == JOURNAL


def test_a_second_signal_does_not_cut_the_putting_back_short(site: Site):
    process = site.start(str(site.source), block={"restart": [1, 2]})
    site.wait_until_blocked("restart", process)
    os.killpg(process.pid, signal.SIGHUP)
    site.wait_until_blocked("restart", process, number=2)
    os.killpg(process.pid, signal.SIGINT)
    os.killpg(process.pid, signal.SIGTERM)
    site.release_block("restart", number=2)
    run = site.finish(process)
    assert run.last == INTERRUPTED_BACK
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not (site.data / NEW).exists()
    assert site.state()["restarts"] == [OLD]


def test_a_terminal_that_is_gone_does_not_stop_the_putting_back(site: Site):
    process = site.start(str(site.source), block={"restart": [1]})
    site.wait_until_blocked("restart", process)
    # Nobody reads what the script writes any more: each line it writes fails.
    process.stdout.close()
    os.killpg(process.pid, signal.SIGINT)
    assert process.wait(timeout=60) != 0
    assert not site.state()["unexpected"]
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not (site.data / NEW).exists()
    assert site.state()["restarts"] == [OLD]
    assert site.state()["mount"] == str(site.data / OLD)
