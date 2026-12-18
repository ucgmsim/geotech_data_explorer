"""Run auto-update on a made-up base folder and a made-up bot, with stand-ins.

The site is that of ``tests/test_update_data.py``; its release also holds
``auto-update.sh``. The bot's folder is ``tmp_path/"bot"``: one finished
version, NEW, in ``builds/2027-01-09/upload/``, and the bot's ``gex``, a
stand-in that answers from the state's ``bot_status``. ``bash`` records its
calls, so that each run of the release's ``update-data.sh`` is seen.
"""

import fcntl
import hashlib
import json
import os
import shutil
import signal
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from stand_ins import EARLIER, FILES, NEW, NEW_BUILD, OLD, Run, make_version
from test_update_data import RELEASE_ID
from test_update_data import Site as UpdateDataSite

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="auto-update uses POSIX shell tools.",
)
GROUP = "geotech"
AS_GROUP = ["--reuid", "nobody", "--regid", GROUP, "--clear-groups", "--"]
# The bot's folder in the release's settings; the tests' is under tmp_path.
BOT_FOLDER = "/mnt/new_data/geotech_bot"
NOW = 1800000000  # the stand-in clock
NOW_UTC = "2027-01-15T08:00:00Z"
LATER, LATER_BUILD = "2027-02-01_gex-1.0.0", "2027-02-01T00:00:00Z-later05"

DONE = f"done: the site serves {NEW}; before it served {OLD}"
USAGE = "refused: give run, status, on, off, resume or slack-address"
UNREADABLE = "the bot's status could not be read"
UNKNOWN_FORM = "the bot's status has a form this release does not know"
BUSY = "another command held the data"
STOPPED = "failed: automatic updates are stopped: "
WORDS = {
    "refused": "the version was refused, and nothing was changed",
    "put_back": "the site did not come up on the version and was put back",
    "down": (
        "the site did not come up on the version, and not on the data before either"
    ),
    "cut": "an update was cut short",
    "named": "the bot names a version that cannot be used",
}
LINK = (
    "<https://github.com/ucgmsim/geotech_data_explorer/blob/main/docker/mantle/"
    "README.md#9-automatic-updates|What to do>"
)
ADDRESS = "https://hooks.slack.com/services/T0000/B0000/xxxxxxxxxxxxxxxx"
SET = "done: the Slack address is set; its value is not printed"
NOT_AN_ADDRESS = (
    "refused: that is not the address of a Slack incoming webhook; nothing was changed"
)
WAITS = "A message waits for Slack: "
DOWN = "Slack did not take the message (HTTP status 503)."
DAY = 86400
UNTIL = "Automatic updates are stopped until a person has looked."
MESSAGES = {
    "done": "Website: now shows the data of {new} (before: {old}).",
    "refused": (
        "Website: could not take {new}. Nothing was changed: it still shows {old}. "
        f"{UNTIL} {LINK}"
    ),
    "put_back": (
        f"Website: did not come up on {{new}} and was put back on {{old}}. {UNTIL} {LINK}"
    ),
    "down": (
        "Website: MAY BE DOWN. It did not come up on {new}, and not on {old} either. "
        f"A person is needed now. {LINK}"
    ),
    "cut": (
        "Website: an update to {new} was cut short (a restart of the machine, "
        f"or a kill). {UNTIL} {LINK}"
    ),
    "named": (
        "Website: the bot names a version that cannot be used. Nothing was changed. "
        f"{UNTIL} {LINK}"
    ),
    "reminder": f"Website: automatic updates are still stopped, since {{new}}. {LINK}",
    "no_work": (
        "Website: the updater could not do its work for 24 hours in a row "
        f"({{new}}). It keeps trying. {LINK}"
    ),
}


class Site(UpdateDataSite):
    """The site of update-data's tests, with auto-update, and the bot's folder."""

    scripts = (*UpdateDataSite.scripts, "auto-update.sh", "slack_post.py")

    def __init__(self, tmp_path: Path) -> None:
        self.bot = tmp_path.resolve() / "bot"
        self.workspace = self.bot / "builds" / "2027-01-09"
        self.gex = self.bot / "code/geotech_extract/.venv/bin/gex"
        self.toml = self.bot / "bot.toml"
        super().__init__(tmp_path)
        self.state_folder = self.base / "auto-update-state"
        self.upload = self.make_upload()
        self.toml.write_text("# The bot's settings: gex reads them, nothing else.\n")
        self.stand_in_at(self.gex)
        self.record("bash")
        self.set(bot_status=self.answer(NEW, self.workspace))

    def make_release(self) -> None:
        """The release of update-data's tests, with the bot's folder of the test."""
        super().make_release()
        # The stand-in service never comes back by itself: a site that is down
        # is waited for a second, not four minutes.
        for name, old, new in [
            ("deployment.env", BOT_FOLDER, str(self.bot)),
            ("auto-update.sh", "auto_wait_back=240\n", "auto_wait_back=1\n"),
        ]:
            path = self.release / name
            text = path.read_text()
            assert old in text, f"{old!r} is not in {name}"
            path.write_text(text.replace(old, new))
        (self.base / "auto-update").symlink_to(f"releases/{RELEASE_ID}/auto-update.sh")

    def make_upload(self, **stamps: object) -> Path:
        """The bot's version NEW as the bot leaves it: three databases, their sums."""
        folder = self.workspace / "upload" / NEW
        if folder.exists():
            shutil.rmtree(folder)
        make_version(folder, NEW_BUILD, **stamps)
        write_sums(folder)
        return folder

    @staticmethod
    def answer(name: object, workspace: object) -> dict:
        """What the bot's gex says where its last version is NAME in WORKSPACE."""
        if isinstance(workspace, Path):
            workspace = str(workspace)
        return {"format": 1, "last_version": {"name": name, "workspace": workspace}}

    def serve(self, version: str, build: str) -> None:
        """Make the site serve VERSION, a folder of the build BUILD."""
        make_version(self.data / version, build)
        (self.data / "current").unlink()
        (self.data / "current").symlink_to(version)
        self.set(mount=str(self.data / version), build=build)

    def command(self, arguments: tuple[str, ...]) -> list[str]:
        return [str(self.base / "auto-update"), *arguments]

    def update_data(self, *arguments: str, **options: object) -> Run:
        """Run update-data by hand, as a person does."""
        return self.execute([str(self.base / "update-data"), *arguments], **options)

    def updates(self) -> list[list[str]]:
        """The arguments of each run of update-data.sh that auto-update made."""
        script = str(self.release / "update-data.sh")
        calls = self.state()["calls"]
        return [call[2:] for call in calls if call[:2] == ["bash", script]]

    def file(self, name: str) -> str | None:
        """What a file of the state folder holds; None where it is not there."""
        path = self.state_folder / name
        return path.read_text() if path.exists() else None

    def set_address(self, mode: int = 0o600, owner: str = "root:root") -> Path:
        """Put the made-up Slack address where the installer does, as root's."""
        folder = self.base / "secret"
        folder.mkdir(exist_ok=True)
        path = folder / "slack_webhook"
        path.write_text(ADDRESS + "\n")
        path.chmod(mode)
        found = path.stat()
        owners = self.state()["owners"]
        self.set(owners={**owners, f"{found.st_dev}:{found.st_ino}": owner})
        return path

    def slack_calls(self, run: Run) -> list[list[str]]:
        """The calls of the posting that setpriv was given."""
        return [
            call for call in run.calls("setpriv") if call[-1].endswith("slack_post.py")
        ]

    def untold(self) -> list[str]:
        return (self.file("untold") or "").splitlines()

    def write(self, name: str, text: str) -> None:
        """Write a file of the state folder, as an earlier run left it."""
        self.state_folder.mkdir(exist_ok=True)
        (self.state_folder / name).write_text(text)


@pytest.fixture
def site(tmp_path: Path) -> Site:
    return Site(tmp_path)


def write_sums(folder: Path) -> None:
    (folder / "SHA256SUMS.txt").write_text(
        "".join(
            f"{hashlib.sha256((folder / name).read_bytes()).hexdigest()}  {name}\n"
            for name in FILES
        )
    )


def message(kind: str, new: str = NEW, old: str = OLD) -> str:
    return MESSAGES[kind].format(new=new, old=old)


def note(
    site: Site,
    kind: str,
    version: str = NEW,
    before: str = OLD,
    reminded: int = NOW,
) -> str:
    """The note STOPPED, line by line."""
    lines = [
        f"at={NOW_UTC}",
        f"kind={kind}",
        f"version={version}",
        f"before={before}",
        "detail=journalctl -u nzgd_map-auto-update.service",
        f"go_on=sudo {site.base}/auto-update resume",
        f"reminded={reminded}",
    ]
    return "".join(line + "\n" for line in lines)


def assert_stopped(site: Site, run: Run, kind: str, version: str = NEW) -> None:
    """A stop of KIND: the note, the message, and no version in trying."""
    assert run.returncode == 1, run.output
    assert run.last == STOPPED + WORDS[kind]
    assert site.file("STOPPED") == note(site, kind, version)
    assert site.untold() == [message(kind, version)]
    assert site.file("trying") is None
    assert site.file("seen") is None


def assert_nothing_this_hour(
    site: Site, run: Run, reason: str, count: int = 1, since: str = NOW_UTC
) -> None:
    """Nothing done, nothing stopped, nothing told: one more hour without work."""
    assert run.returncode == 0, run.output
    assert run.last == f"done: nothing this hour: {reason}"
    assert site.file("could-not-work") == (
        f"count={count}\nsince={since}\nreason={reason}\n"
    )
    assert site.file("STOPPED") is None
    assert site.file("trying") is None
    assert site.file("untold") is None
    assert site.file("seen") is None
    assert site.links() == {"current": OLD, "previous": EARLIER}


def as_nobody() -> list[str]:
    """What setpriv is given to run the posting with no rights."""
    return ["--reuid", "nobody", "--regid", "nogroup", "--clear-groups", "--"]


@contextmanager
def held(lock: Path) -> Iterator[None]:
    """Hold LOCK as another command holds it (flock), until the block ends."""
    with open(lock, "a") as stream:
        fcntl.flock(stream, fcntl.LOCK_EX | fcntl.LOCK_NB)
        yield


# ----------------------------------------------------------- a new version


def test_a_new_version_is_put_on(site: Site):
    run = site.run("run")
    assert run.returncode == 0, run.output
    assert run.last == DONE
    assert site.updates() == [["--read-group", GROUP, str(site.upload)]]
    # update-data's lines are passed on as they are, its last one among them.
    assert (
        f"done: the site serves {NEW} (build {NEW_BUILD}); before it served {OLD}"
        in run.lines
    )
    assert site.links() == {"current": NEW, "previous": OLD}
    assert site.file("seen") == f"{NEW}\n"
    assert site.untold() == [message("done")]
    # The state folder is root's, and it and its files are readable by all.
    assert sorted(path.name for path in site.state_folder.iterdir()) == [
        ".lock",
        "seen",
        "untold",
    ]
    assert site.owner(site.state_folder) == "root:root"
    assert site.state_folder.stat().st_mode & 0o777 == 0o755
    for path in site.state_folder.iterdir():
        assert path.stat().st_mode & 0o777 == 0o644, path.name


def test_data_named_for_its_build_is_always_replaced(site: Site):
    # The site serves data named for its build, as before the bot: such a
    # name sorts after every name of the bot, and is no step back from one.
    served = "build-2026-12-11T105811Z-abc1234"
    site.serve(served, "2026-12-11T10:58:11Z-abc1234")
    run = site.run("run")
    assert run.last == f"done: the site serves {NEW}; before it served {served}"
    assert site.links() == {"current": NEW, "previous": served}
    assert site.untold() == [message("done", old=served)]


def test_two_versions_of_one_day_are_not_a_step_back(site: Site):
    # Only the dates are compared: 1.0.1 sorts after 1.0.0, on the same day.
    served = "2027-01-09_gex-1.0.1"
    site.serve(served, "2027-01-09T00:00:00Z-same006")
    run = site.run("run")
    assert run.last == f"done: the site serves {NEW}; before it served {served}"
    assert site.links()["current"] == NEW


def test_a_name_of_another_form_is_not_put_in_a_message(site: Site):
    site.serve("made-by-hand", "2026-12-20T00:00:00Z-byhand7")
    run = site.run("run")
    assert run.returncode == 0, run.output
    assert site.links()["current"] == NEW
    assert site.untold() == [message("done", old="(a version without a usable name)")]


# ------------------------------------------------------- nothing to do now


def test_nothing_new_changes_nothing(site: Site):
    site.write("seen", f"{NEW}\n")
    site.write("could-not-work", "count=3\nsince=2027-01-15T05:00:00Z\nreason=x\n")
    run = site.run("run")
    assert run.returncode == 0, run.output
    assert run.last == f"done: nothing new; the bot's last version is {NEW}"
    assert site.updates() == [] and run.restarts() == 0
    assert site.file("untold") is None
    # The run did its work this hour: the hours without work begin again.
    assert site.file("could-not-work") is None
    assert site.file("seen") == f"{NEW}\n"


def test_no_version_yet(site: Site):
    run = site.run("run", bot_status={"format": 1, "last_version": None})
    assert run.returncode == 0, run.output
    assert run.last == "done: the bot has no version yet"
    assert site.updates() == [] and run.restarts() == 0
    assert site.file("seen") is None and site.file("untold") is None


def test_a_version_a_person_put_on_is_noted(site: Site):
    site.serve(NEW, NEW_BUILD)
    run = site.run("run")
    assert run.returncode == 0, run.output
    assert run.last == f"done: the site serves {NEW} already"
    assert site.file("seen") == f"{NEW}\n"
    assert site.updates() == [] and run.restarts() == 0
    assert site.file("untold") is None


def test_an_older_version_is_left_alone(site: Site):
    site.serve(LATER, LATER_BUILD)
    run = site.run("run")
    assert run.returncode == 0, run.output
    assert run.last == f"done: {NEW} is older than {LATER}; left alone"
    assert site.file("seen") == f"{NEW}\n"
    assert site.updates() == [] and run.restarts() == 0
    assert site.links()["current"] == LATER
    assert site.file("untold") is None


def test_after_going_back_by_hand_the_site_is_left_alone(site: Site):
    assert site.run("run").last == DONE
    back = site.update_data("--back")
    assert back.returncode == 0, back.output
    assert site.links() == {"current": OLD, "previous": NEW}
    starts = len(site.state()["restarts"])
    run = site.run("run")
    assert run.returncode == 0, run.output
    assert run.last == f"done: nothing new; the bot's last version is {NEW}"
    assert len(site.state()["restarts"]) == starts
    assert site.links() == {"current": OLD, "previous": NEW}
    assert len(site.updates()) == 1


# ----------------------------------------------------------------- stops


def test_a_refusal_stops(site: Site):
    site.make_upload(curated_schema_version=2)
    run = site.run("run", check="real")
    assert_stopped(site, run, "refused")
    assert site.updates() == [["--read-group", GROUP, str(site.upload)]]
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert run.restarts() == 0
    assert not (site.data / NEW).exists()


def test_a_stop_is_not_tried_again(site: Site):
    site.make_upload(curated_schema_version=2)
    assert site.run("run", check="real").returncode == 1
    stopped = site.file("STOPPED")
    run = site.run("run", check="real", now=NOW + 3600)
    assert run.returncode == 0, run.output
    assert run.last == f"done: stopped since {NOW_UTC}; nothing was done"
    assert len(site.updates()) == 1
    assert len(site.state()["gex_ran"]) == 1
    assert site.untold() == [message("refused")]
    assert site.file("STOPPED") == stopped


def test_a_failure_that_was_put_back_stops(site: Site):
    run = site.run("run", start_faults=["fail"])
    assert_stopped(site, run, "put_back")
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert site.state()["mount"] == str(site.data / OLD)


def test_a_site_that_did_not_come_back_is_said_loudly(site: Site):
    run = site.run("run", every_start_fails=True)
    assert_stopped(site, run, "down")
    assert site.links() == {"current": OLD, "previous": EARLIER}


def test_a_run_that_was_cut_short_is_a_stop(site: Site):
    site.write("trying", f"{NEW}\n")
    run = site.run("run")
    assert_stopped(site, run, "cut")
    assert site.updates() == []
    assert site.state()["gex_ran"] == []
    assert run.restarts() == 0


def test_a_killed_run_is_a_stop_at_the_next(site: Site):
    # A kill of every process of the run while update-data starts (as
    # systemd does when the run takes too long): it is not known how far
    # update-data came, so the next run stops.
    process = site.start("run", block={"bash": [2]})
    site.wait_until_blocked("bash", process, number=2)
    assert site.file("trying") == f"{NEW}\n"
    site.interrupt(process, "SIGTERM")
    run = site.finish(process)
    assert run.returncode == 128 + signal.SIGTERM
    assert run.last == "failed: interrupted"
    assert site.file("trying") == f"{NEW}\n"
    assert site.file("STOPPED") is None
    run = site.run("run")
    assert_stopped(site, run, "cut")


def test_an_interrupted_run_before_an_update_changes_nothing(site: Site):
    process = site.start("run", block={"gex": [1]})
    site.wait_until_blocked("gex", process)
    os.kill(process.pid, signal.SIGTERM)
    site.release_block("gex")
    run = site.finish(process)
    assert run.returncode == 128 + signal.SIGTERM
    assert run.last == "failed: interrupted"
    assert site.updates() == []
    assert sorted(path.name for path in site.state_folder.iterdir()) == [".lock"]


# --------------------------------------------------- nothing this hour


def test_a_busy_data_lock_is_not_a_stop(site: Site):
    with held(site.data / ".lock"):
        run = site.run("run")
        assert_nothing_this_hour(site, run, BUSY)
        # The next hour: one more, since the first.
        run = site.run("run", now=NOW + 3600)
        assert_nothing_this_hour(site, run, BUSY, count=2)
    assert site.updates() == []
    assert site.state()["gex_ran"] == []
    # Once the data is free, the run does its work and the count goes.
    run = site.run("run", now=NOW + 7200)
    assert run.last == DONE
    assert site.file("could-not-work") is None


def test_not_now_from_update_data_is_not_a_stop(site: Site):
    process = site.start("run", block={"bash": [2]})
    site.wait_until_blocked("bash", process, number=2)
    assert site.file("trying") == f"{NEW}\n"
    # Another command takes the data's lock just before update-data does.
    with held(site.data / ".lock"):
        site.release_block("bash", number=2)
        run = site.finish(process)
    assert "refused: another update of the data is running" in run.lines
    assert_nothing_this_hour(site, run, BUSY)
    assert site.updates() == [["--read-group", GROUP, str(site.upload)]]
    assert run.restarts() == 0


def test_a_site_that_is_not_healthy_is_left_alone(site: Site):
    run = site.run("run", health="unhealthy")
    assert_nothing_this_hour(site, run, "the site is not healthy")
    assert site.updates() == []
    assert site.state()["gex_ran"] == []


def test_a_release_that_does_not_run_does_nothing(site: Site):
    site.unit.write_text(site.unit.read_text().replace(RELEASE_ID, "20261006"))
    run = site.run("run")
    assert_nothing_this_hour(site, run, "this release is not the one that runs")
    assert site.updates() == []
    assert site.state()["gex_ran"] == []


@pytest.mark.parametrize(
    "status, reason",
    [
        ("fail", UNREADABLE),
        ("garbage", UNREADABLE),
        ({"format": 2, "last_version": None}, UNKNOWN_FORM),
        ({"format": "1", "last_version": None}, UNKNOWN_FORM),
        ({"format": True, "last_version": None}, UNKNOWN_FORM),
        ({"last_version": None}, UNKNOWN_FORM),
        ([{"format": 1, "last_version": None}], UNREADABLE),
        ({"format": 1}, UNREADABLE),
        ({"format": 1, "last_version": NEW}, UNREADABLE),
    ],
    ids=[
        "gex fails",
        "not JSON",
        "format 2",
        "format as text",
        "format true",
        "no format",
        "not an object",
        "no last_version",
        "last_version not an object",
    ],
)
def test_a_status_that_cannot_be_used_changes_nothing(
    site: Site, status: object, reason: str
):
    run = site.run("run", bot_status=status)
    assert_nothing_this_hour(site, run, reason)
    assert site.updates() == [] and run.restarts() == 0


@pytest.mark.parametrize("size", [1024 * 1024, 1024 * 1024 + 1])
def test_an_answer_of_more_than_one_mib_is_not_read(site: Site, size: int):
    # gex prints the answer and a newline: SIZE bytes in all.
    answer = site.answer(NEW, site.workspace)
    answer["padding"] = ""
    answer["padding"] = "x" * (size - len(json.dumps(answer)) - 1)
    run = site.run("run", bot_status=answer)
    if size > 1024 * 1024:
        assert_nothing_this_hour(site, run, UNREADABLE)
        assert site.updates() == []
    else:
        assert run.last == DONE


# ------------------------------------------------- what the bot names


@pytest.mark.parametrize(
    "named, version",
    [
        ("a name with a slash", ""),
        ("a name of two dots", ""),
        ("a name that is not a string", ""),
        ("a name with a newline", ""),
        ("a relative workspace", NEW),
        ("a workspace that is not a string", NEW),
        ("a folder outside the bot's", NEW),
        ("a link out of the bot's folder", NEW),
        ("a link to another version", NEW),
        ("a folder that is not there", NEW),
    ],
)
def test_what_the_bot_names_is_checked(site: Site, named: str, version: str):
    outside = site.folder / "outside"
    name: object = NEW
    workspace: object = str(site.workspace)
    if named == "a name with a slash":
        name = f"{NEW}/../{NEW}"
    elif named == "a name of two dots":
        name = ".."
    elif named == "a name that is not a string":
        name = 20270109
    elif named == "a name with a newline":
        name = f"{NEW}\n{NEW}"
    elif named == "a relative workspace":
        # It names the right folder from where the run starts: still refused.
        workspace = str(site.workspace.relative_to(site.folder))
    elif named == "a workspace that is not a string":
        workspace = None
    elif named == "a folder outside the bot's":
        write_sums(make_version(outside / "upload" / NEW, NEW_BUILD))
        workspace = str(outside)
    elif named == "a link out of the bot's folder":
        write_sums(make_version(outside / NEW, NEW_BUILD))
        shutil.rmtree(site.upload)
        site.upload.symlink_to(outside / NEW)
    elif named == "a link to another version":
        site.upload.rename(site.upload.with_name("2027-01-08_gex-1.0.0"))
        site.upload.symlink_to("2027-01-08_gex-1.0.0")
    else:
        workspace = str(site.bot / "builds" / "2027-01-10")
    run = site.run("run", bot_status=site.answer(name, workspace))
    assert_stopped(site, run, "named", version)
    assert site.updates() == [] and run.restarts() == 0
    assert site.links() == {"current": OLD, "previous": EARLIER}


# ---------------------------------------------------------------- rights


def test_the_status_is_asked_with_the_groups_rights_only(site: Site):
    run = site.run("run")
    assert run.last == DONE
    asked = [call for call in run.calls("setpriv") if str(site.gex) in call]
    assert asked == [
        [*AS_GROUP, "timeout", "120", str(site.gex), "bot", "status"]
        + [str(site.toml), "--json"]
    ]
    assert run.calls("gex") == [["bot", "status", str(site.toml), "--json"]]
    # gex ran with the group's rights alone, in /; root never ran it. It was
    # given no descriptor but the first three: not the lock of the runs.
    assert run.state["gex_ran"] == [[GROUP, "/", []]]
    # The status, the sums and the three databases: each with the group's rights.
    assert run.state["groups_asked"] == [GROUP] * 5


def test_the_note_holds_no_line_of_a_script(site: Site):
    site.make_upload(curated_schema_version=2)
    run = site.run("run", check="real")
    refusal = "refused: /data/curated.db has schema version 2; this app reads version 3"
    assert refusal in run.lines
    assert run.last == STOPPED + WORDS["refused"]
    assert site.file("STOPPED") == note(site, "refused")
    for path in site.state_folder.iterdir():
        text = path.read_text()
        assert "schema version" not in text and "curated.db" not in text, path.name


def test_a_second_run_at_once_does_nothing(site: Site):
    first = site.start("run", block={"bash": [2]})
    site.wait_until_blocked("bash", first, number=2)
    second = site.run("run")
    assert second.returncode == 0, second.output
    assert second.last == "done: another run works"
    assert site.state()["gex_ran"] == [[GROUP, "/", []]]  # the first run's only
    site.release_block("bash", number=2)
    run = site.finish(first)
    assert run.last == DONE
    assert len(site.updates()) == 1
    assert site.untold() == [message("done")]


# ----------------------------------------------------------- refusals


@pytest.mark.parametrize("who", [{"uid": "1000"}, {"hostname": "hypocentre"}])
def test_it_runs_only_with_sudo_on_mantle(site: Site, who: dict[str, str]):
    run = site.run("run", **who)
    assert run.last == "refused: run this with sudo on Mantle"
    assert run.returncode == 1
    assert {call[0] for call in run.state["calls"]} <= {"bash", "id", "hostname"}
    assert not site.state_folder.exists()


@pytest.mark.parametrize("arguments", [[], ["unknown"], ["run", "--other"], ["--run"]])
def test_wrong_usage_is_refused(site: Site, arguments: list[str]):
    run = site.run(*arguments)
    assert run.last == USAGE
    assert run.returncode == 1
    assert not site.state_folder.exists()


@pytest.mark.parametrize("settings", ["none", "no toml", "a group of another form"])
def test_a_release_without_the_settings_is_refused(site: Site, settings: str):
    env = site.release / "deployment.env"
    lines = env.read_text().splitlines()
    if settings == "none":
        lines = [line for line in lines if not line.startswith("NZGD_MAP_BOT_")]
    elif settings == "no toml":
        lines = [line for line in lines if not line.startswith("NZGD_MAP_BOT_TOML=")]
    else:
        lines = [
            "NZGD_MAP_BOT_GROUP=--geotech"
            if line.startswith("NZGD_MAP_BOT_GROUP=")
            else line
            for line in lines
        ]
    env.write_text("\n".join(lines) + "\n")
    # A setting in the environment does not stand in for one.
    extra = {
        "NZGD_MAP_BOT_FOLDER": str(site.bot),
        "NZGD_MAP_BOT_GEX": str(site.gex),
        "NZGD_MAP_BOT_TOML": str(site.toml),
        "NZGD_MAP_BOT_GROUP": GROUP,
    }
    run = site.run("run", extra=extra)
    assert run.last == "refused: this release has no settings for the bot"
    assert run.returncode == 1
    assert not site.state_folder.exists()
    assert site.state()["gex_ran"] == []


# ------------------------------------------------- what was left to be done


def test_steps_0_and_2_leave_the_count_of_hours_as_it_is(site: Site):
    counted = "count=3\nsince=2027-01-15T05:00:00Z\nreason=x\n"
    site.write("could-not-work", counted)
    with held(site.state_folder / ".lock"):
        run = site.run("run")
    assert run.last == "done: another run works"
    assert site.file("could-not-work") == counted
    site.write("STOPPED", note(site, "refused"))
    run = site.run("run")
    assert run.last == f"done: stopped since {NOW_UTC}; nothing was done"
    assert site.file("could-not-work") == counted


def test_a_stop_after_step_3_ends_the_count_of_hours(site: Site):
    site.write("could-not-work", "count=3\nsince=2027-01-15T05:00:00Z\nreason=x\n")
    site.make_upload(curated_schema_version=2)
    run = site.run("run", check="real")
    assert_stopped(site, run, "refused")
    assert site.file("could-not-work") is None


def test_a_refusal_while_the_site_does_not_come_back_is_down(site: Site):
    site.make_upload(curated_schema_version=2)
    process = site.start("run", block={"bash": [2]}, check="real")
    site.wait_until_blocked("bash", process, number=2)
    site.set(health="unhealthy")  # update-data refuses; the site is down
    site.release_block("bash", number=2)
    run = site.finish(process)
    assert any(line.startswith("refused:") for line in run.lines), run.output
    assert_stopped(site, run, "down")


def test_the_data_before_is_that_which_the_site_serves_after_the_try(site: Site):
    # A person's own update ended after step 3 and before update-data held the
    # data's lock: it took the site's data then, and so does the note.
    site.make_upload(curated_schema_version=2)
    process = site.start("run", block={"bash": [2]}, check="real")
    site.wait_until_blocked("bash", process, number=2)
    site.serve(LATER, LATER_BUILD)
    site.release_block("bash", number=2)
    run = site.finish(process)
    assert run.returncode == 1, run.output
    assert site.file("STOPPED") == note(site, "refused", before=LATER)
    assert site.untold() == [message("refused", old=LATER)]


# ------------------------------------------------------- the posting


def test_a_message_is_posted_with_the_address_on_standard_input(site: Site):
    site.set_address()
    run = site.run("run")
    assert run.last == DONE
    assert run.returncode == 0
    assert run.state["posted"] == [(ADDRESS, message("done"))]
    assert site.file("untold") is None
    # The posting is run with no rights, and the address is on no command line.
    assert site.slack_calls(run) == [
        [*as_nobody(), "python3", "-I", str(site.release / "slack_post.py")]
    ]
    for call in run.state["calls"]:
        assert "hooks.slack.com" not in " ".join(call), call
    assert "hooks.slack.com" not in run.output
    assert ADDRESS not in run.output
    assert WAITS not in run.output


def test_a_message_slack_did_not_take_is_posted_later(site: Site):
    site.set_address()
    site.make_upload(curated_schema_version=2)
    run = site.run("run", check="real", slack="down")
    assert_stopped(site, run, "refused")  # the run is what it is without Slack
    assert f"{WAITS}{DOWN}" in run.lines
    assert run.state["posted"] == []
    assert run.output.splitlines()[-1] == run.last
    run = site.run("run", now=NOW + 3600, slack="ok")
    assert run.returncode == 0, run.output
    assert run.last == f"done: stopped since {NOW_UTC}; nothing was done"
    assert run.state["posted"] == [(ADDRESS, message("refused"))]
    assert site.file("untold") is None
    assert len(site.updates()) == 1


def test_messages_keep_their_order_and_at_most_twenty_wait(site: Site):
    waiting = [f"Website: message {number}." for number in range(25)]
    site.write("untold", "".join(line + "\n" for line in waiting))
    run = site.run("run")  # no address: all wait, and the done message too
    assert run.last == DONE
    assert site.untold() == [*waiting, message("done")][-20:]
    assert f"{WAITS}no address is set" in run.lines
    kept = site.untold()
    # Slack down: the first that it does not take ends the posting, at each of
    # the two postings of a run (the start and the end).
    site.set_address()
    run = site.run("run", slack="down", now=NOW + 3600)
    assert len(site.slack_calls(run)) == 2
    assert site.untold() == kept
    run = site.run("run", slack="ok", now=NOW + 7200)
    assert [text for _, text in run.state["posted"]] == kept
    assert site.file("untold") is None


def test_without_an_address_the_run_is_the_same(site: Site):
    run = site.run("run")
    assert run.returncode == 0
    assert run.last == DONE
    assert site.untold() == [message("done")]
    assert f"{WAITS}no address is set" in run.lines
    assert site.slack_calls(run) == []
    assert site.links() == {"current": NEW, "previous": OLD}


def test_an_address_file_that_others_can_read_is_not_used(site: Site):
    site.set_address(mode=0o644)
    run = site.run("run")
    assert run.last == DONE
    assert run.state["posted"] == [] and site.slack_calls(run) == []
    assert site.untold() == [message("done")]
    assert f"{WAITS}the Slack address file is not one that can be used" in run.lines
    site.set_address(owner="nzgd_map:nzgd_map")  # not root's
    run = site.run("run", now=NOW + 3600)
    assert run.state["posted"] == [] and site.slack_calls(run) == []
    assert ADDRESS not in run.output


def test_an_address_without_a_final_newline_is_posted(site: Site):
    path = site.set_address()
    path.write_text(ADDRESS)
    run = site.run("run")
    assert run.state["posted"] == [(ADDRESS, message("done"))]


def test_a_stop_is_recalled_each_week(site: Site):
    site.make_upload(curated_schema_version=2)
    assert site.run("run", check="real").returncode == 1
    reminder = message("reminder", "2027-01-15")
    run = site.run("run", now=NOW + 6 * DAY)
    assert run.returncode == 0, run.output
    assert site.untold() == [message("refused")]
    run = site.run("run", now=NOW + 7 * DAY)
    assert run.last == f"done: stopped since {NOW_UTC}; nothing was done"
    assert site.untold() == [message("refused"), reminder]
    assert site.file("STOPPED") == note(site, "refused", reminded=NOW + 7 * DAY)
    site.run("run", now=NOW + 8 * DAY)
    assert site.untold() == [message("refused"), reminder]
    site.run("run", now=NOW + 14 * DAY)
    assert site.untold() == [message("refused"), reminder, reminder]


@pytest.mark.parametrize("before, told", [(22, False), (23, True), (24, False)])
def test_a_day_without_work_is_told_once(site: Site, before: int, told: bool):
    # BEFORE hours have gone: this run is the next one.
    site.write(
        "could-not-work",
        f"count={before}\nsince=2027-01-14T08:00:00Z\nreason=the site is not healthy\n",
    )
    run = site.run("run", health="unhealthy")
    assert run.last == "done: nothing this hour: the site is not healthy"
    reason = "the site is not healthy"
    assert site.untold() == ([message("no_work", reason)] if told else [])
    if told:
        run = site.run("run", health="healthy")  # a good run: the count goes
        assert site.file("could-not-work") is None


def test_a_day_without_work_is_told_again_each_week(site: Site):
    for count, told in [(24 + 168 - 1, True), (24 + 168, False), (24 + 167 * 2, False)]:
        site.write("untold", "")
        site.write(
            "could-not-work",
            f"count={count}\nsince=2027-01-14T08:00:00Z\nreason=the site is not healthy\n",
        )
        site.run("run", health="unhealthy")
        assert bool(site.untold()) == told, count


def test_twenty_three_runs_in_a_row_tell_nothing_and_the_24th_tells(site: Site):
    for number in range(1, 25):
        run = site.run("run", health="unhealthy", now=NOW + number * 3600)
        assert run.returncode == 0, run.output
        assert len(site.untold()) == (1 if number == 24 else 0), number
    site.run("run", health="unhealthy", now=NOW + 25 * 3600)
    assert len(site.untold()) == 1


# ---------------------------------------------------- the Slack address


def test_the_address_is_set_without_being_shown(site: Site):
    run = site.run("slack-address", input=ADDRESS + "\n")
    assert run.returncode == 0, run.output
    assert run.last == SET
    folder, path = site.base / "secret", site.base / "secret/slack_webhook"
    assert path.read_text() == ADDRESS + "\n"
    assert path.stat().st_mode & 0o777 == 0o600
    assert folder.stat().st_mode & 0o777 == 0o700
    assert site.owner(path) == "root:root" and site.owner(folder) == "root:root"
    assert sorted(item.name for item in folder.iterdir()) == ["slack_webhook"]
    assert "hooks.slack.com" not in run.output
    for call in run.state["calls"]:
        assert "hooks.slack.com" not in " ".join(call), call
    assert run.state["gex_ran"] == []
    # What it sets is what the next run posts with.
    run = site.run("run")
    assert run.state["posted"] == [(ADDRESS, message("done"))]


def test_the_address_is_set_from_input_without_a_newline_and_without_bot_settings(
    site: Site,
):
    env = site.release / "deployment.env"
    env.write_text(
        "".join(
            line + "\n"
            for line in env.read_text().splitlines()
            if not line.startswith("NZGD_MAP_BOT_")
        )
    )
    run = site.run("slack-address", input=ADDRESS)
    assert run.last == SET, run.output
    assert (site.base / "secret/slack_webhook").read_text() == ADDRESS + "\n"


@pytest.mark.parametrize(
    "line", ["", "https://example.org/x", "https://hooks.slack.com/services/T/B/x y"]
)
def test_another_address_is_not_set(site: Site, line: str):
    other = "https://hooks.slack.com/services/T1111/B1111/yyyyyyyyyyyyyyyy"
    path = site.set_address()
    path.write_text(other + "\n")
    run = site.run("slack-address", input=line + "\n")
    assert run.returncode == 1
    assert run.last == NOT_AN_ADDRESS
    assert path.read_text() == other + "\n"
    assert sorted(item.name for item in path.parent.iterdir()) == ["slack_webhook"]
    assert not site.state_folder.exists()


def test_the_address_is_not_set_where_there_is_none_to_read(site: Site):
    run = site.run("slack-address", input="")
    assert run.last == NOT_AN_ADDRESS
    assert not (site.base / "secret").exists()


@pytest.mark.parametrize("who", [{"uid": "1000"}, {"hostname": "hypocentre"}])
def test_the_address_is_set_only_with_sudo_on_mantle(site: Site, who: dict[str, str]):
    run = site.run("slack-address", input=ADDRESS + "\n", **who)
    assert run.last == "refused: run this with sudo on Mantle"
    assert not (site.base / "secret").exists()


# --------------------------------------- signals and the posting (fix round 1)


def test_a_posting_at_the_start_does_not_ignore_signals_for_update_data(site: Site):
    site.set_address()
    site.write("untold", "Website: an earlier message.\n")
    process = site.start("run", block={"restart": [1]})
    site.wait_until_blocked("restart", process)
    os.killpg(process.pid, signal.SIGTERM)
    site.release_block("restart")
    run = site.finish(process)
    assert run.state["posted"] == [(ADDRESS, "Website: an earlier message.")]
    # update-data heard it, and put the site back on the earlier data (it
    # goes on after the run, which a signal ended at once).
    deadline = time.monotonic() + 20
    while site.state()["restarts"][-1:] != [OLD]:
        assert time.monotonic() < deadline, "update-data did not put the site back"
        time.sleep(0.01)
    time.sleep(0.3)
    assert run.last == "failed: interrupted"
    assert run.returncode == 128 + signal.SIGTERM
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert site.state()["restarts"][-1] == OLD


def test_a_signal_in_the_posting_at_the_end_cuts_nothing_short(site: Site):
    site.set_address()
    site.write(
        "could-not-work",
        "count=23\nsince=2027-01-14T08:00:00Z\nreason=the site is not healthy\n",
    )
    process = site.start("run", health="unhealthy", block={"slack": [1]})
    site.wait_until_blocked("slack", process)
    site.interrupt(process, "SIGTERM", whom="the script")
    site.release_block("slack")
    run = site.finish(process)
    assert run.returncode == 0, run.output
    assert run.last == "done: nothing this hour: the site is not healthy"
    assert run.state["posted"] == [
        (ADDRESS, message("no_work", "the site is not healthy"))
    ]
    assert site.file("untold") is None


def test_a_line_that_slack_took_is_gone_even_if_the_run_is_killed_after(site: Site):
    site.set_address()
    site.write("untold", "Website: one.\nWebsite: two.\n")
    process = site.start("run", block={"slack": [2]})
    site.wait_until_blocked("slack", process, number=2)
    assert site.untold() == ["Website: two."]
    os.killpg(process.pid, signal.SIGKILL)
    process.communicate()
    assert site.untold() == ["Website: two."]


def test_a_call_of_the_posting_that_is_not_the_expected_one_does_not_run(site: Site):
    call = [str(site.bin / "setpriv"), *as_nobody(), "python3", "-I"]
    # The stand-in refuses it (a result that notes it as unexpected), and so
    # never runs the real posting, which would reach Slack.
    with pytest.raises(AssertionError, match="slack_post.py"):
        site.execute([*call, str(site.release / "slack_post.py"), ADDRESS])
    assert site.state()["posted"] == []
