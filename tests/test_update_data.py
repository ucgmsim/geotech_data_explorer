"""Run update-data on a made-up base folder, with stand-ins for the server.

The scripts run from a copy of a release folder under ``tmp_path``, with the
stand-ins of ``tests/stand_ins.py``: the stand-in service "serves" the folder
that ``data/current`` named at its last start; the stand-in ``docker run``
runs the app's own ``check_data`` on the folder it is given.
"""

import hashlib
import os
import shutil
import signal
import subprocess
from collections import Counter
from pathlib import Path

import pytest
from stand_ins import (
    ANCIENT,
    ANCIENT_BUILD,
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
    snapshot,
)

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="update-data uses POSIX shell tools.",
)
TEMPLATE_BASE = "/mnt/new_data/web_apps/nzgd_map"
RELEASE_ID = "20261201"
IMAGE_ID = "sha256:" + "c" * 64
STATIONS = "geoNet_stats+2023-06-28.ll"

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
NOT_NOW = 75
REHEARSED = (
    f"failed: a rehearsal: the site was taken to {NEW} and put back; "
    f"it serves {OLD} again"
)
OLDER = "These older folders are no longer used and may be removed by hand:"


class Site(Machine):
    """A base folder as Mantle has it, a release, the source and the stand-ins."""

    # The scripts copied into the release; the tests of auto-update add theirs.
    scripts: tuple[str, ...] = ("update-data.sh", "data-lib.sh")

    def __init__(self, tmp_path: Path) -> None:
        folder = tmp_path.resolve()
        self.base = folder / "base"
        self.data = self.base / "data"
        self.data.mkdir(parents=True)
        for name, build in [(EARLIER, EARLIER_BUILD), (OLD, OLD_BUILD)]:
            make_version(self.data / name, build)
        (self.data / "current").symlink_to(OLD)
        (self.data / "previous").symlink_to(EARLIER)
        (self.data / STATIONS).write_text("172.63 -43.53 STATION\n")
        self.source = make_version(folder / "upload" / NEW, NEW_BUILD)
        self.unit = folder / "unit" / "nzgd_map.service"
        self.release = self.base / "releases" / RELEASE_ID
        self.make_release()
        super().__init__(
            folder,
            base=str(self.base),
            unit=str(self.unit),
            loaded_unit=self.unit.read_text(),
            images=[IMAGE_ID],
            running_image=IMAGE_ID,
            mount=str(self.data / OLD),
            build=OLD_BUILD,
        )

    def make_release(self) -> None:
        """Copy the scripts into a release folder, with the server's paths replaced."""
        self.release.mkdir(parents=True)
        replaced = {
            "/etc/systemd/system/nzgd_map.service": str(self.unit),
            "/usr/bin/docker": "docker",
        }
        seen = set()
        for name in self.scripts:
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
        return self.execute(self.command(arguments), cwd=cwd, extra=extra, **options)

    def start(self, *arguments: str, **options: object) -> subprocess.Popen:
        """Start update-data in a session of its own, as a terminal would."""
        return self.launch(self.command(arguments), **options)

    def links(self) -> dict[str, str | None]:
        return links(self.data)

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


def test_the_older_folders_leave_out_what_a_rollback_goes_back_to(site: Site):
    # The release that runs was installed while ANCIENT served: its rollback
    # with --with-data goes back to ANCIENT, which must stay.
    make_version(site.data / ANCIENT, ANCIENT_BUILD)
    (site.release / "previous-data").write_text(ANCIENT + "\n")
    run = site.run(str(site.source))
    assert run.last == DONE
    assert run.lines[-3:-1] == [OLDER, str(site.data / EARLIER)]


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


def test_a_request_for_the_build_that_fails_is_tried_again(site: Site):
    run = site.run(str(site.source), failing_requests=2)
    assert run.last == DONE
    assert run.state["failing_requests"] == 0
    (call,) = run.calls("curl")
    # Never through a proxy that the environment names; a few tries.
    assert call[call.index("--noproxy") + 1] == "*"
    assert call[call.index("--retry") + 1] == "5"
    assert call[call.index("--retry-delay") + 1] == "2"
    assert "--retry-all-errors" in call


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
    assert run.returncode == NOT_NOW
    assert not run.calls("systemctl") and not run.calls("sudo")
    assert not (site.data / ".lock").exists()
    assert not (site.data / NEW).exists()


@pytest.mark.parametrize("arguments", [["SOURCE"], ["--back"]])
def test_without_curl_nothing_is_changed(site: Site, arguments: list[str]):
    (site.bin / "curl").unlink()
    run = site.run(*[str(site.source) if a == "SOURCE" else a for a in arguments])
    assert run.lines[-2:] == [
        "curl is not on this machine.",
        "refused: a step failed (see the lines above); nothing was changed",
    ]
    assert run.returncode != 0
    assert not run.calls("systemctl") and not run.calls("sudo")
    assert not (site.data / ".lock").exists()
    assert not (site.data / NEW).exists()
    assert site.links() == {"current": OLD, "previous": EARLIER}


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
    assert second.returncode == NOT_NOW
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


@pytest.mark.parametrize("inside", ["data", "data/.incoming.Ab3dEf9h", "data/x/y"])
def test_a_folder_inside_the_data_folder_is_refused(site: Site, inside: str):
    # Only a version's own folder, directly under data/, may be given.
    if inside != "data":
        make_version(site.base / inside, NEW_BUILD)
    run = site.run(str(site.base / inside))
    resolved = (site.base / inside).resolve()
    assert run.last == f"refused: {resolved} is already inside the app's data folder"
    assert run.restarts() == 0 and not site.state()["checked"]
    assert site.links() == {"current": OLD, "previous": EARLIER}


@pytest.mark.parametrize("given", ["a copy elsewhere", "data/" + OLD, "data/current"])
def test_the_data_that_is_served_is_refused(site: Site, given: str):
    if given == "a copy elsewhere":
        folder = make_version(site.folder / "upload" / OLD, OLD_BUILD)
    else:
        folder = site.base / given
    run = site.run(str(folder))
    assert run.last == f"refused: the site serves {OLD} already"
    assert run.returncode == NOT_NOW
    assert_nothing_changed(site, run)
    assert not site.state()["checked"]


def test_a_version_folder_under_data_is_used_as_it_is(site: Site):
    site.record("cp")
    site.record("cmp")
    run = site.run(str(site.data / EARLIER))
    assert run.last == (
        f"done: the site serves {EARLIER} (build {EARLIER_BUILD}); before it served {OLD}"
    )
    assert site.links() == {"current": EARLIER, "previous": OLD}
    # Nothing was copied, nor compared (cmp compares the units, as always).
    assert not run.calls("cp")
    assert not any(call[-1].endswith(".db") for call in run.calls("cmp"))
    assert site.state()["checked"] == [str(site.data / EARLIER)]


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


OTHER_DATA = (
    f"refused: a data folder named {NEW} is already here, with other data in it"
)


def test_a_version_that_is_here_is_refused(site: Site):
    (site.data / NEW).mkdir()
    (site.data / NEW / "kept.txt").write_text("this folder is never written over")
    run = site.run(str(site.source))
    assert run.last == OTHER_DATA
    assert run.returncode != 0
    assert [path.name for path in (site.data / NEW).iterdir()] == ["kept.txt"]
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not site.state()["checked"]
    assert site.leftovers() == []


def test_a_copy_that_is_here_and_equal_is_used_as_it_is(site: Site):
    shutil.copytree(site.source, site.data / NEW)
    before = snapshot(site.data / NEW)
    site.record("cp")
    # The first time the site does not come up: the folder is not this run's,
    # so it is not removed; the second time it serves.
    run = site.run(str(site.source), start_faults=["fail"])
    assert run.last == PUT_BACK
    assert snapshot(site.data / NEW) == before
    run = site.run(str(site.source))
    assert run.last == DONE
    assert f"data/{NEW} holds the same data, and is used as it is." in run.lines
    assert not run.calls("cp")
    assert snapshot(site.data / NEW) == before
    assert site.links() == {"current": NEW, "previous": OLD}


def test_a_copy_that_is_here_with_other_data_is_refused(site: Site):
    shutil.copytree(site.source, site.data / NEW)
    changed = site.data / NEW / "site_context.db"
    data = bytearray(changed.read_bytes())
    data[-1] ^= 1  # one byte
    changed.write_bytes(bytes(data))
    before = snapshot(site.data / NEW)
    run = site.run(str(site.source))
    assert run.last == OTHER_DATA
    assert snapshot(site.data / NEW) == before
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert run.restarts() == 0 and not site.state()["checked"]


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


def test_not_now_refusals_end_with_status_75(site: Site):
    # The data that is served, given again.
    run = site.run(str(site.base / "data" / OLD))
    assert run.last == f"refused: the site serves {OLD} already"
    assert run.returncode == NOT_NOW
    assert_nothing_changed(site, run)
    # A second run while one works.
    first = site.start(str(site.source), block={"check": [1]})
    site.wait_until_blocked("check", first)
    second = site.run(str(site.source))
    assert second.last == "refused: another update of the data is running"
    assert second.returncode == NOT_NOW
    site.release_block("check")
    assert site.finish(first).last == DONE


def test_other_refusals_keep_status_1(site: Site):
    (site.source / "vs30_estimates.db").unlink()
    run = site.run(str(site.source))
    assert run.last.startswith("refused: ")
    assert run.returncode == 1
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


# ------------------------------------------------------ --rehearse-failure


def test_a_rehearsed_failure_goes_to_the_new_data_and_comes_back(site: Site):
    run = site.run("--rehearse-failure", str(site.source))
    assert run.last == REHEARSED
    assert run.returncode == 1
    assert (
        f"Rehearsal: the site came up on {NEW}; now acting as if it had not."
        in run.lines
    )
    assert run.restarts() == 2
    assert site.state()["restarts"] == [NEW, OLD]
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not (site.data / NEW).exists()
    assert site.state()["mount"] == str(site.data / OLD)
    assert not any(line.startswith("done:") for line in run.lines)


def test_a_rehearsal_where_the_site_does_not_come_up_is_a_real_failure(site: Site):
    run = site.run("--rehearse-failure", str(site.source), start_faults=["fail"])
    assert run.last == PUT_BACK
    assert run.returncode == 1
    assert JOURNAL in run.lines
    assert not any(line.startswith("Rehearsal:") for line in run.lines)
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not (site.data / NEW).exists()


def test_a_rehearsal_that_really_fails_says_so(site: Site):
    run = site.run("--rehearse-failure", str(site.source), every_start_fails=True)
    assert run.last == NOT_BACK
    assert run.returncode == 1
    assert site.links() == {"current": OLD, "previous": EARLIER}


@pytest.mark.parametrize("read_group", [False, True])
def test_a_rehearsal_keeps_a_version_that_it_did_not_make(site: Site, read_group: bool):
    # The version is here already, from an earlier update (the hourly run's
    # rehearsal of a version that it put on before, and that a person went
    # back from): it is used as it is, and the way back leaves it in place.
    options = []
    if read_group:
        write_all_sums(site)
        options = ["--read-group", GROUP]
    shutil.copytree(site.source, site.data / NEW)
    before = snapshot(site.data / NEW)
    run = site.run(*options, "--rehearse-failure", str(site.source))
    assert run.last == REHEARSED
    assert f"data/{NEW} holds the same data, and is used as it is." in run.lines
    assert snapshot(site.data / NEW) == before
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert site.state()["restarts"] == [NEW, OLD]


@pytest.mark.parametrize(
    "arguments",
    [
        ["--rehearse-failure"],
        ["--rehearse-failure", "--back"],
        ["--back", "--rehearse-failure"],
        ["--rehearse-failure", "--rehearse-failure", "SOURCE"],
    ],
)
def test_a_rehearsal_needs_a_folder(site: Site, arguments: list[str]):
    run = site.run(*[str(site.source) if a == "SOURCE" else a for a in arguments])
    assert (
        run.last == "refused: give the folder that holds the three databases, or --back"
    )
    assert run.returncode == 1
    assert not run.calls("systemctl") and not run.calls("sudo")


# ----------------------------------------------------------- --read-group

GROUP = "geotech"
USAGE = "refused: give the folder that holds the three databases, or --back"
# The arguments of setpriv before the command it runs with the group's rights.
AS_GROUP = ["--reuid", "nobody", "--regid", GROUP, "--clear-groups", "--"]
# The real commands that read what a file holds.
READERS = ["cat", "cp", "cmp", "sha256sum", "python3"]


def write_all_sums(site: Site) -> None:
    site.write_sums([site.sum_line(name) for name in FILES])


def run_as_group(run: Run) -> list[list[str]]:
    """The commands that setpriv ran with the group's rights."""
    calls = run.calls("setpriv")
    assert all(call[: len(AS_GROUP)] == AS_GROUP for call in calls), calls
    return [call[len(AS_GROUP) :] for call in calls]


def names_a_path_under(folder: Path, call: list[str]) -> bool:
    return any(
        given == str(folder) or given.startswith(f"{folder}/") for given in call[1:]
    )


def copy_here(site: Site) -> Path:
    """data/NEW, holding the source's three databases, as a run leaves it."""
    (site.data / NEW).mkdir()
    for name in FILES:
        shutil.copyfile(site.source / name, site.data / NEW / name)
    return site.data / NEW


def test_with_a_read_group_the_good_path_is_the_same(site: Site):
    write_all_sums(site)
    run = site.run("--read-group", GROUP, str(site.source))
    assert run.returncode == 0, run.output
    assert run.last == DONE
    assert site.links() == {"current": NEW, "previous": OLD}
    version = site.data / NEW
    assert sorted(path.name for path in version.iterdir()) == FILES
    for name in FILES:
        assert (version / name).stat().st_mode & 0o777 == 0o644
        assert (version / name).read_bytes() == (site.source / name).read_bytes()
    # The sums and each database, read once each, all with the group's rights.
    assert run.state["groups_asked"] == [GROUP] * 4
    assert "SQLite checks each copy" not in run.output
    assert site.state()["checked"] == [str(version)]
    assert site.leftovers() == []


def test_with_a_read_group_root_opens_no_file_of_the_source(site: Site):
    write_all_sums(site)
    for name in READERS:
        site.record(name)
    run = site.run("--read-group", GROUP, str(site.source))
    assert run.last == DONE
    through = run_as_group(run)
    assert sorted(through) == sorted(
        ["cat", "--", str(site.source / name)] for name in ["SHA256SUMS.txt", *FILES]
    )
    # A command that setpriv ran is recorded twice: as setpriv's call, and as
    # its own. The calls that are left were made by root.
    by_root = Counter(
        tuple(call) for call in run.state["calls"] if call[0] in READERS
    ) - Counter(tuple(call) for call in through)
    assert any(call[0] == "sha256sum" for call in by_root)  # root checks its copies
    assert [
        call for call in by_root.elements() if names_a_path_under(site.source, call)
    ] == []


@pytest.mark.parametrize(
    "where", ["curated.db", "SHA256SUMS.txt", "curated.db, with a copy here"]
)
def test_a_link_to_a_file_the_group_cannot_read_is_refused(site: Site, where: str):
    write_all_sums(site)
    here = copy_here(site) if where.endswith("with a copy here") else None
    before = snapshot(here) if here else None
    name = where.split(",")[0]
    secret = site.folder / "root-only"
    secret.write_text("SECRET-MARK\n")
    (site.source / name).unlink()
    (site.source / name).symlink_to(secret)

    run = site.run("--read-group", GROUP, str(site.source), unreadable=[str(secret)])

    assert run.last == f"refused: the copy of {site.source} is not whole"
    assert run.returncode == 1
    assert f"cat: {site.source / name}: Permission denied" in run.lines
    if here:
        assert snapshot(here) == before
        assert site.links() == {"current": OLD, "previous": EARLIER}
        assert run.restarts() == 0 and not site.state()["checked"]
    else:
        assert_nothing_changed(site, run)
    assert site.leftovers() == []
    assert "SECRET-MARK" not in run.output
    for path in site.data.rglob("*"):
        if path.is_file():
            assert b"SECRET-MARK" not in path.read_bytes(), path


@pytest.mark.parametrize("copy", ["none", "a copy here"])
def test_with_a_read_group_sums_are_required(site: Site, copy: str):
    here = copy_here(site) if copy == "a copy here" else None
    before = snapshot(here) if here else None
    run = site.run("--read-group", GROUP, str(site.source))
    assert run.last == f"refused: {site.source} holds no SHA256SUMS.txt"
    assert run.returncode == 1
    if here:
        assert snapshot(here) == before
        assert site.links() == {"current": OLD, "previous": EARLIER}
        assert run.restarts() == 0
    else:
        assert_nothing_changed(site, run)
    assert site.leftovers() == []
    assert not run.calls("setpriv")


def test_with_a_read_group_the_folder_is_named_as_a_version(site: Site):
    source = make_version(site.folder / "elsewhere" / "databases", NEW_BUILD)
    (source / "SHA256SUMS.txt").write_text(
        "".join(
            f"{hashlib.sha256((source / name).read_bytes()).hexdigest()}  {name}\n"
            for name in FILES
        )
    )
    site.record("python3")
    run = site.run("--read-group", GROUP, str(source))
    assert run.last == (
        "refused: with --read-group the folder must be named as a version of the bot"
    )
    assert run.returncode == 1
    assert_nothing_changed(site, run)
    # No build id was read from the source as root.
    assert not any(names_a_path_under(source, call) for call in run.calls("python3"))
    assert not run.calls("setpriv")


def test_with_a_read_group_a_copy_that_is_here_is_compared_through_the_group(
    site: Site,
):
    write_all_sums(site)
    here = copy_here(site)
    before = snapshot(here)
    site.record("cmp")
    site.record("cp")
    run = site.run("--read-group", GROUP, str(site.source))
    assert run.last == DONE
    assert f"data/{NEW} holds the same data, and is used as it is." in run.lines
    assert sorted(run_as_group(run)) == sorted(
        ["cat", "--", str(site.source / name)] for name in FILES
    )
    # cmp reads the source from the group's reader, and names only the copy.
    compared = [call for call in run.calls("cmp") if call[-1].endswith(".db")]
    assert compared == [["-s", "--", "-", str(here / name)] for name in FILES]
    assert not run.calls("cp")
    assert snapshot(here) == before


def test_with_a_read_group_a_copy_that_is_here_with_other_data_is_refused(
    site: Site,
):
    # The files differ in their first byte: cmp ends at once, while the reader
    # still has much to give. That is other data, not a file that cannot be read.
    write_all_sums(site)
    here = copy_here(site)
    large = bytes(1024 * 1024)
    (site.source / "curated.db").write_bytes(b"a" + large)
    (here / "curated.db").write_bytes(b"b" + large)
    before = snapshot(here)
    run = site.run("--read-group", GROUP, str(site.source))
    assert run.last == OTHER_DATA
    assert run.returncode == 1
    assert snapshot(here) == before
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert run.restarts() == 0 and not site.state()["checked"]


@pytest.mark.parametrize(
    "check, options, sums",
    [
        ("sha256sum", ["--read-group", GROUP], True),
        ("sha256sum", [], True),
        ("python3", [], False),
    ],
    ids=["the sums, through the group", "the sums", "SQLite"],
)
def test_the_copy_is_root_s_alone_until_it_is_checked(
    site: Site, check: str, options: list[str], sums: bool
):
    # A file that another account put in place of a database is refused by
    # the check: until then no other account may enter the copy's folder.
    if sums:
        write_all_sums(site)
    site.record(check)
    process = site.start(*options, str(site.source), block={check: [1]})
    site.wait_until_blocked(check, process)
    (incoming,) = site.leftovers()
    folder = site.data / incoming
    (call,) = [call for call in site.state()["calls"] if call[0] == check]
    assert names_a_path_under(folder, call)  # the check of the copies has begun
    assert folder.stat().st_mode & 0o077 == 0
    site.release_block(check)
    run = site.finish(process)
    assert run.last == DONE
    version = site.data / NEW
    assert version.stat().st_mode & 0o777 == 0o755
    for name in FILES:
        assert (version / name).stat().st_mode & 0o777 == 0o644


def test_a_reader_named_in_the_environment_is_not_taken(site: Site):
    write_all_sums(site)
    site.record("cp")
    run = site.run(str(site.source), extra={"data_reader": "setpriv"})
    assert run.last == DONE
    # Root copies the source, as without --read-group always.
    assert sorted(call[1] for call in run.calls("cp")) == sorted(
        str(site.source / name) for name in FILES
    )
    assert not run.calls("setpriv") and run.state["groups_asked"] == []


@pytest.mark.parametrize("group", ["", "Geo tech", "-x", "a" * 33])
def test_a_bad_group_name_is_wrong_usage(site: Site, group: str):
    run = site.run("--read-group", group, str(site.source))
    assert run.last == USAGE
    assert run.returncode == 1
    assert not run.calls("setpriv")
    assert not run.calls("systemctl") and not run.calls("sudo")


@pytest.mark.parametrize(
    "arguments",
    [
        ["--read-group", GROUP, "--back"],
        ["--back", "--read-group", GROUP],
        ["--read-group", GROUP, "--read-group", GROUP, "SOURCE"],
        ["--read-group", GROUP],
        ["--read-group"],
    ],
)
def test_a_read_group_needs_a_folder_and_is_given_once(
    site: Site, arguments: list[str]
):
    run = site.run(*[str(site.source) if a == "SOURCE" else a for a in arguments])
    assert run.last == USAGE
    assert run.returncode == 1
    assert not run.calls("setpriv")
    assert not run.calls("systemctl") and not run.calls("sudo")


@pytest.mark.parametrize(
    "options",
    [
        ["--read-group", GROUP, "--rehearse-failure"],
        ["--rehearse-failure", "--read-group", GROUP],
    ],
)
def test_a_read_group_goes_with_a_rehearsal(site: Site, options: list[str]):
    write_all_sums(site)
    run = site.run(*options, str(site.source))
    assert run.last == REHEARSED
    assert run.state["groups_asked"] == [GROUP] * 4
    assert site.links() == {"current": OLD, "previous": EARLIER}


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


def test_an_interruption_under_a_rehearsal_is_a_real_interruption(site: Site):
    process = site.start("--rehearse-failure", str(site.source), block={"restart": [1]})
    site.wait_until_blocked("restart", process)
    os.kill(process.pid, signal.SIGTERM)
    site.release_block("restart")
    run = site.finish(process)
    assert run.returncode == 128 + signal.SIGTERM
    assert run.last == INTERRUPTED_BACK
    assert not any(line.startswith("Rehearsal:") for line in run.lines)
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert not (site.data / NEW).exists()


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
