"""Run auto-update on a made-up base folder and a made-up bot, with stand-ins.

The site is that of ``tests/test_update_data.py``; its release also holds
``auto-update.sh``. The bot's folder is ``tmp_path/"bot"``: one finished
version, NEW, in ``builds/2027-01-09/upload/``, and the bot's ``gex``, a
stand-in that answers from the state's ``bot_status``. ``bash`` records its
calls, so that each run of the release's ``update-data.sh`` is seen.
"""

import contextlib
import fcntl
import hashlib
import importlib.util
import io
import json
import os
import shutil
import signal
import time
import urllib.error
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from stand_ins import (
    EARLIER,
    FILES,
    MANTLE,
    NEW,
    NEW_BUILD,
    OLD,
    Run,
    make_version,
    tree,
)
from test_update_data import RELEASE_ID
from test_update_data import Site as UpdateDataSite

pytestmark = pytest.mark.skipif(
    os.name != "posix" or shutil.which("bash") is None,
    reason="auto-update uses POSIX shell tools.",
)
GROUP = "geotech"
AS_GROUP = [
    "--reuid",
    "nobody",
    "--regid",
    GROUP,
    "--clear-groups",
    "--reset-env",
    "--",
]
TIMER = "nzgd_map-auto-update.timer"
# The bot's folder in the release's settings; the tests' is under tmp_path.
BOT_FOLDER = "/mnt/new_data/geotech_bot"
NOW = 1800000000  # the stand-in clock
NOW_UTC = "2027-01-15T08:00:00Z"
LATER, LATER_BUILD = "2027-02-01_gex-1.0.0", "2027-02-01T00:00:00Z-later05"

DONE = f"done: the site serves {NEW}; before it served {OLD}"
USAGE = "refused: give run, status, on, off, resume, slack-address or slack-mention"
UNREADABLE = "the bot's status could not be read"
UNKNOWN_FORM = "the bot's status has a form this release does not know"
BUSY = "another command held the data"
ERROR = "the run ended with an error"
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
# The people to name in Slack: made-up member ids, and how a message names them.
PEOPLE = ["U0000000001", "W0000000002"]
NAMED = " (<@U0000000001> <@W0000000002>)"
NAMES_NO_ONE = " (The file slack_mention cannot be used, so this message names no one.)"
PEOPLE_TEST = (
    "Website: test message. These people are named when automatic updates "
    "need a person: "
)
PEOPLE_SET = (
    "done: the people to name are set ({count}); a test message that names them "
    "is in Slack"
)
PEOPLE_SET_UNSENT = (
    "done: the people to name are set ({count}); no test message was sent, for "
    "there is no usable Slack address"
)
NOT_AN_ID = (
    "refused: a Slack member id begins with U or W, and has capital letters and "
    "digits only; nothing was changed"
)
TOO_MANY = "refused: at most 10 people can be named; nothing was changed"
NOBODY = "done: nobody is named in the messages now"
A_FOLDER = (
    "refused: secret/slack_mention is a folder; remove it by hand; nothing was changed"
)


class Site(UpdateDataSite):
    """The site of update-data's tests, with auto-update, and the bot's folder."""

    scripts = (*UpdateDataSite.scripts, "auto-update.sh", "slack_post.py")

    def __init__(self, tmp_path: Path) -> None:
        self.timer_unit = tmp_path.resolve() / "unit" / TIMER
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
            # The reader of the bot's answer may wait two seconds, not 130.
            ("auto-update.sh", "timeout 130 python3", "timeout 2 python3"),
            (
                "auto-update.sh",
                "/etc/systemd/system/" + TIMER,
                str(self.timer_unit),
            ),
        ]:
            path = self.release / name
            text = path.read_text()
            assert old in text, f"{old!r} is not in {name}"
            path.write_text(text.replace(old, new))
        (self.base / "auto-update").symlink_to(f"releases/{RELEASE_ID}/auto-update.sh")

    def install_timer(self, enabled: bool = False) -> None:
        """Install the timer's unit, as a release that has it does."""
        self.timer_unit.write_text("[Timer]\n")
        self.set(timer_installed=True, timer_enabled=enabled)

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

    def set_people(
        self,
        text: str | bytes,
        mode: int = 0o600,
        owner: str = "root:root",
        name: str = "slack_mention",
    ) -> Path:
        """Write the file of the people to name (TEXT), as root's, 600."""
        folder = self.base / "secret"
        folder.mkdir(exist_ok=True)
        path = folder / name
        path.write_bytes(text if isinstance(text, bytes) else text.encode())
        path.chmod(mode)
        found = path.stat()
        owners = self.state()["owners"]
        self.set(owners={**owners, f"{found.st_dev}:{found.st_ino}": owner})
        return path

    def secrets(self) -> list[str]:
        """The names in the folder secret/."""
        return sorted(path.name for path in (self.base / "secret").iterdir())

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
    rehearsal: bool = False,
) -> str:
    """The note STOPPED, line by line."""
    lines = [
        f"at={NOW_UTC}",
        f"kind={kind}",
        f"version={version}",
        f"before={before}",
        "detail=journalctl -u nzgd_map-auto-update.service",
        f"go_on=sudo {site.base}/auto-update resume",
        *(["rehearsal=yes"] if rehearsal else []),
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
        "last-run",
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


@pytest.mark.parametrize("noted", [False, True])
def test_going_back_by_hand_holds_only_where_a_run_noted_the_version(
    site: Site, noted: bool
):
    # A person puts the bot's version on by hand, and goes back from it.
    on = site.update_data(str(site.upload))
    assert on.returncode == 0, on.output
    if noted:  # a run in between noted it: "Dealt with" names it
        assert site.run("run").last == f"done: the site serves {NEW} already"
    back = site.update_data("--back")
    assert back.returncode == 0, back.output
    assert site.links() == {"current": OLD, "previous": NEW}
    dealt = site.run("status", now=NOW + 1800).lines
    assert (f"Dealt with: {NEW}" in dealt) == noted
    run = site.run("run", now=NOW + 3600)
    assert run.returncode == 0, run.output
    if noted:
        assert run.last == f"done: nothing new; the bot's last version is {NEW}"
        assert site.links() == {"current": OLD, "previous": NEW}
        assert site.file("untold") is None
    else:  # not noted: the hourly run puts it on again
        assert run.last == DONE
        assert site.links() == {"current": NEW, "previous": OLD}
        assert site.untold() == [message("done")]


def test_the_bot_s_next_version_after_one_dealt_with_is_put_on(site: Site):
    site.write("seen", f"{NEW}\n")
    folder = site.bot / "builds" / "2027-02-01" / "upload" / LATER
    write_sums(make_version(folder, LATER_BUILD))
    run = site.run("run", bot_status=site.answer(LATER, folder.parent.parent))
    assert run.returncode == 0, run.output
    assert run.last == f"done: the site serves {LATER}; before it served {OLD}"
    assert site.updates() == [["--read-group", GROUP, str(folder)]]
    assert site.links() == {"current": LATER, "previous": OLD}
    assert site.file("seen") == f"{LATER}\n"
    assert site.untold() == [message("done", LATER)]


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
    assert run.last == "refused: interrupted; nothing was changed"
    assert site.updates() == []
    # Nothing of the site, nor of a version: only the hour without work, and
    # when the run ended.
    assert sorted(path.name for path in site.state_folder.iterdir()) == [
        ".lock",
        "could-not-work",
        "last-run",
    ]
    assert site.file("could-not-work") == (
        f"count=1\nsince={NOW_UTC}\nreason={ERROR}\n"
    )
    assert site.file("last-run") == f"at={NOW_UTC}\nended=refused\n"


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
        ("a workspace with a space in its path", NEW),
        ("a workspace through a link to a name with a newline", NEW),
    ],
)
def test_what_the_bot_names_is_checked(site: Site, named: str, version: str):
    outside = site.folder / "outside"
    name: object = NEW
    workspace: object = str(site.workspace)
    if named in [
        "a workspace with a space in its path",
        "a workspace through a link to a name with a newline",
    ]:
        # Inside the bot's folder, under the version's own name: only the
        # characters of the path are wrong. A newline in it would make a line
        # of update-data's that the run takes for its last.
        odd = site.bot / "builds" / ("2027 01 09" if "space" in named else "x\ny")
        shutil.copytree(site.upload, odd / "upload" / NEW)
        workspace = str(odd)
        if "link" in named:
            (site.bot / "builds" / "linked").symlink_to(odd)
            workspace = str(site.bot / "builds" / "linked")
    elif named == "a name with a slash":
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
        [*AS_GROUP, "timeout", "-k", "10", "120", str(site.gex), "bot", "status"]
        + [str(site.toml), "--json"]
    ]
    assert run.calls("gex") == [["bot", "status", str(site.toml), "--json"]]
    # gex ran with the group's rights alone, in /; root never ran it. It was
    # given no descriptor but the first three: not the lock of the runs.
    assert run.state["gex_ran"] == [[GROUP, "/", []]]
    # The status, the sums and the three databases: each with the group's rights.
    assert run.state["groups_asked"] == [GROUP] * 5


def test_a_bot_that_does_not_hear_its_time_limit_is_killed(site: Site):
    # Its time limit, and the KILL after it, shortened to a second each here.
    script = site.release / "auto-update.sh"
    limit = 'timeout -k 10 120 "$NZGD_MAP_BOT_GEX"'
    text = script.read_text()
    assert limit in text
    script.write_text(text.replace(limit, 'timeout -k 1 1 "$NZGD_MAP_BOT_GEX"'))
    started = time.monotonic()
    run = site.run("run", bot_status="deaf")
    assert_nothing_this_hour(site, run, UNREADABLE)
    assert time.monotonic() - started < 15


def test_no_line_that_the_bot_writes_reaches_the_journal(site: Site):
    run = site.run("run", bot_status="fail")
    assert_nothing_this_hour(site, run, UNREADABLE)
    assert "memory cannot be read" not in run.output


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


@pytest.mark.parametrize(
    "arguments",
    [
        [],
        ["unknown"],
        ["run", "--other"],
        ["--run"],
        ["resume", "--other"],
        ["resume", "--rehearse-failure"],
        ["run", "--skip"],
        ["run", "--rehearse-failure", "--skip"],
        ["status", "--skip"],
        ["on", "now"],
        ["off", ""],
        ["run", ""],
        ["resume", "--skip", "--skip"],
        ["run", ":slack-mention:"],
        ["off", "slack-mention:"],
        ["on", "x:slack-mention:y", "z"],
        ["x:slack-mention", "U0000000001"],
        ["slack-address", ":slack-mention:"],
        ["status", "a:slack-mention:"],
        ["slack-mention", "--none", "U0000000001"],
        ["slack-mention"],
    ],
)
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


def pids_of(script: Path) -> list[int]:
    """The processes that run SCRIPT, from /proc."""
    found = []
    for entry in Path("/proc").iterdir():
        if not entry.name.isdigit():
            continue
        try:
            argv = (entry / "cmdline").read_bytes().split(b"\0")
        except OSError:
            continue
        if len(argv) > 1 and argv[1] == str(script).encode():
            found.append(int(entry.name))
    return found


def test_a_try_that_left_the_site_down_on_the_new_version_is_said_loudly(site: Site):
    # update-data could not put the links back: data/current names the new
    # version, on which the site is not healthy. It may be down: the loud
    # message, with the version before as data/previous names it.
    process = site.start("run", block={"restart": [1]})
    site.wait_until_blocked("restart", process)
    assert site.links()["current"] == NEW
    site.set(start_faults=["unhealthy"])
    site.data.chmod(0o555)
    try:
        site.release_block("restart")
        run = site.finish(process)
    finally:
        site.data.chmod(0o755)
    assert (
        f"failed: the site did not come up on {NEW}, and not on {OLD} either: "
        "look at nzgd_map.service"
    ) in run.lines
    assert site.links() == {"current": NEW, "previous": OLD}
    assert_stopped(site, run, "down")


@pytest.mark.skipif(not Path("/proc/self").exists(), reason="no /proc here")
def test_a_try_killed_after_the_switch_with_the_site_up_on_it_is_cut_short(
    site: Site,
):
    # update-data is killed after the switch, and the site then comes up on
    # the new version: what was left half done is not known, and the site is
    # up. The stop is that of an update cut short, whatever the last line.
    process = site.start("run", block={"restart": [1]})
    site.wait_until_blocked("restart", process)
    pids = pids_of(site.release / "update-data.sh")
    assert len(pids) == 1, pids
    os.kill(pids[0], signal.SIGKILL)
    site.release_block("restart")
    run = site.finish(process)
    # update-data's last line was "Restarting ...": it said no line of its end.
    restarting = f"Restarting the site on {NEW}; this can take some minutes."
    assert restarting in run.lines
    assert not [line for line in run.lines if line.startswith("failed: the site")]
    assert site.links() == {"current": NEW, "previous": OLD}
    assert site.state()["mount"] == str(site.data / NEW)
    assert run.returncode == 1
    assert run.last == STOPPED + WORDS["cut"]
    assert site.file("STOPPED") == note(site, "cut", before=NEW)
    assert site.untold() == [message("cut")]
    assert site.file("trying") is None


def test_a_stop_whose_message_could_not_be_kept_is_told_at_the_next_run(site: Site):
    # untold cannot be written (a folder in its place): the stop is noted, and
    # its message is not. trying stays, so that the next run tells the team.
    site.make_upload(curated_schema_version=2)
    (site.state_folder / "untold").mkdir(parents=True)
    run = site.run("run", check="real")
    assert run.returncode == 1
    assert run.last == "failed: a step failed (see the lines above)"
    assert site.file("STOPPED") == note(site, "refused")
    assert site.file("trying") == f"{NEW}\n"
    (site.state_folder / "untold").rmdir()
    assert_stopped(site, site.run("run", check="real"), "cut")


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


def network_words() -> str:
    """What slack_post.py writes where it cannot reach Slack at all."""
    path = MANTLE / "slack_post.py"
    spec = importlib.util.spec_from_file_location("slack_post", path)
    assert spec and spec.loader
    slack_post = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(slack_post)

    class Unreachable:
        def open(self, request: object, *, timeout: float) -> object:
            raise urllib.error.URLError("no route to the host")

    said = io.StringIO()
    with contextlib.redirect_stderr(said):
        status = slack_post.main(
            io.StringIO(f"{ADDRESS}\nWebsite: a message.\n"),
            Unreachable(),
            lambda seconds: None,
        )
    assert status == 1
    return said.getvalue().removesuffix("\n")


def test_a_network_error_of_slack_is_said_in_the_words_of_slack_post(site: Site):
    said = network_words()
    assert said == "Slack did not take the message (a network error, URLError)."
    site.set_address()
    run = site.run("run", slack="down", slack_said=said)
    assert run.last == DONE
    assert f"{WAITS}{said}" in run.lines
    site.install_timer()
    run = site.run("on", slack="down", slack_said=said)
    assert f"Slack said: {said}" in run.lines
    assert ADDRESS not in run.output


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


# ------------------------------------------------ that the run is alive


@pytest.mark.parametrize("end", ["done", "refused", "failed"])
def test_a_run_notes_when_and_how_it_ended(site: Site, end: str):
    assert site.run("status").lines[1] == "Last run: none yet"
    if end == "done":
        run = site.run("run")
        assert run.last == DONE
    elif end == "refused":
        site.serve(NEW, NEW_BUILD)
        run = site.run("run", "--rehearse-failure")
        assert run.last.startswith(f"refused: the site serves {NEW} already")
        # A refusal of the run's own is no error: no hour is counted for it.
        assert site.file("could-not-work") is None
    else:
        site.make_upload(curated_schema_version=2)
        run = site.run("run", check="real")
        assert run.last == STOPPED + WORDS["refused"]
    assert site.file("last-run") == f"at={NOW_UTC}\nended={end}\n"
    status = site.run("status", now=NOW + 600)
    assert status.lines[:2] == [
        TOP + "not installed",
        f"Last run: {NOW_UTC}, ended {end}",
    ]


def test_a_run_without_the_lock_notes_nothing(site: Site):
    with held(site.data / ".lock"):
        assert site.run("run").last == f"done: nothing this hour: {BUSY}"
    written = site.file("last-run")
    with held(site.state_folder / ".lock"):
        run = site.run("run", now=NOW + 3600)
    assert run.last == "done: another run works"
    assert site.file("last-run") == written


def test_a_run_that_ends_with_an_error_before_trying_counts_an_hour(site: Site):
    # seen is a folder: the run cannot write it after it looked (step 3).
    site.serve(NEW, NEW_BUILD)
    (site.state_folder / "seen").mkdir(parents=True)
    run = site.run("run")
    assert run.returncode == 1
    assert run.last == (
        "refused: a step failed (see the lines above); nothing was changed"
    )
    assert site.file("could-not-work") == (
        f"count=1\nsince={NOW_UTC}\nreason={ERROR}\n"
    )
    assert site.file("untold") is None
    assert site.file("last-run") == f"at={NOW_UTC}\nended=refused\n"
    status = site.run("status")
    assert status.lines[-2] == f"Hours in a row without work: 1 ({ERROR})"
    # The 24th hour is told as the others are, by the posting at the end.
    site.set_address()
    since = "2027-01-14T08:00:00Z"
    site.write("could-not-work", f"count=23\nsince={since}\nreason={ERROR}\n")
    run = site.run("run", now=NOW + 3600)
    assert run.returncode == 1
    assert site.file("could-not-work") == f"count=24\nsince={since}\nreason={ERROR}\n"
    assert run.state["posted"] == [(ADDRESS, message("no_work", ERROR))]
    assert site.file("untold") is None


def test_a_run_that_stops_or_does_its_work_counts_no_hour(site: Site):
    counted = f"count=3\nsince=2027-01-15T05:00:00Z\nreason={BUSY}\n"
    # A stop at step 1 leaves the count as it is.
    site.write("could-not-work", counted)
    site.write("trying", f"{NEW}\n")
    assert_stopped(site, site.run("run"), "cut")
    assert site.file("could-not-work") == counted
    # A stop after step 3, and a run that ends done:, end it.
    assert site.run("resume").returncode == 0
    site.make_upload(curated_schema_version=2)
    assert site.run("run", check="real").last == STOPPED + WORDS["refused"]
    assert site.file("could-not-work") is None
    site.write("could-not-work", counted)
    assert site.run("resume", "--skip").returncode == 0
    assert site.run("run").last == f"done: nothing new; the bot's last version is {NEW}"
    assert site.file("could-not-work") is None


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


# ------------------------------------------------------ the people to name

USABLE = "U0000000001\nW0000000002\n"
ELEVEN = [f"U00000000{number:02}" for number in range(11)]


def test_the_people_are_set_and_a_test_message_names_them(site: Site):
    site.set_address()
    site.set_people("U0000000009\n")  # an earlier list: it is replaced
    run = site.run("slack-mention", *PEOPLE)
    assert run.returncode == 0, run.output
    assert run.last == PEOPLE_SET.format(count=2)
    folder, path = site.base / "secret", site.base / "secret/slack_mention"
    assert path.read_text() == USABLE
    assert path.stat().st_mode & 0o777 == 0o600
    assert folder.stat().st_mode & 0o777 == 0o700
    assert site.owner(path) == "root:root" and site.owner(folder) == "root:root"
    assert site.secrets() == ["slack_mention", "slack_webhook"]
    # It names the people just given, not those of the file before.
    assert run.state["posted"] == [
        (ADDRESS, PEOPLE_TEST + "<@U0000000001> <@W0000000002>")
    ]
    # Told at once, never through untold; no lock, and the bot is not asked.
    assert not site.state_folder.exists()
    assert run.state["gex_ran"] == []
    assert ADDRESS not in run.output


@pytest.mark.parametrize("address", ["none", "not usable"])
def test_the_people_are_set_without_a_usable_address_and_without_bot_settings(
    site: Site, address: str
):
    env = site.release / "deployment.env"
    env.write_text(
        "".join(
            line + "\n"
            for line in env.read_text().splitlines()
            if not line.startswith("NZGD_MAP_BOT_")
        )
    )
    if address == "not usable":
        site.set_address(mode=0o644)
    run = site.run("slack-mention", *PEOPLE)
    assert run.returncode == 0, run.output
    assert run.last == PEOPLE_SET_UNSENT.format(count=2)
    assert (site.base / "secret/slack_mention").read_text() == USABLE
    assert run.state["posted"] == [] and site.slack_calls(run) == []
    assert not site.state_folder.exists()


def test_the_people_are_not_set_where_slack_does_not_take_the_test_message(
    site: Site,
):
    site.set_address()
    path = site.set_people("# the team\r\nU0000000009\n")
    before = path.read_bytes()
    run = site.run("slack-mention", *PEOPLE, slack="down")
    assert run.returncode == 1
    assert f"Slack said: {DOWN}" in run.lines
    assert run.last == (
        "refused: Slack did not take the test message; nothing was changed"
    )
    assert path.read_bytes() == before
    assert site.secrets() == ["slack_mention", "slack_webhook"]
    assert run.state["posted"] == []


@pytest.mark.parametrize(
    "arguments, last",
    [
        (["u0000000001"], NOT_AN_ID),
        (["U0000000001", "U00000<0001"], NOT_AN_ID),
        (["U00000>0001"], NOT_AN_ID),
        (["U00000 0001"], NOT_AN_ID),
        (["<!channel>"], NOT_AN_ID),
        (["U0000000001\nW0000000002"], NOT_AN_ID),
        (["U123"], NOT_AN_ID),
        (["U" + "0" * 21], NOT_AN_ID),
        ([""], NOT_AN_ID),
        (ELEVEN, TOO_MANY),
        ([], USAGE),
        (["--none", "U0000000001"], USAGE),
        (["U0000000001", "--none"], USAGE),
        (["--other"], USAGE),
        (["U0000000001", "-x"], USAGE),
    ],
    ids=[
        "small letters",
        "a <",
        "a >",
        "a space",
        "the whole channel",
        "a newline",
        "too short",
        "too long",
        "empty",
        "eleven people",
        "no id",
        "--none and an id",
        "an id and --none",
        "another option",
        "an id and an option",
    ],
)
def test_other_people_are_refused_and_nothing_typed_is_shown(
    site: Site, arguments: list[str], last: str
):
    site.set_address()
    path = site.set_people("U0000000009\n")
    before = path.read_bytes()
    run = site.run("slack-mention", *arguments)
    assert run.returncode == 1
    assert run.lines == [last]
    assert path.read_bytes() == before
    assert site.secrets() == ["slack_mention", "slack_webhook"]
    assert run.state["posted"] == [] and site.slack_calls(run) == []
    assert [typed for typed in arguments if typed and typed in run.output] == []


@pytest.mark.parametrize("who", [{"uid": "1000"}, {"hostname": "hypocentre"}])
def test_the_people_are_set_only_with_sudo_on_mantle(site: Site, who: dict[str, str]):
    run = site.run("slack-mention", *PEOPLE, **who)
    assert run.last == "refused: run this with sudo on Mantle"
    assert not (site.base / "secret").exists()


def test_the_same_id_twice_is_written_once_and_ten_people_may_be_named(site: Site):
    site.set_address()
    path = site.base / "secret/slack_mention"
    run = site.run("slack-mention", "U0000000001", "W0000000002", "U0000000001")
    assert run.returncode == 0, run.output
    assert run.last == PEOPLE_SET.format(count=2)
    assert path.read_text() == USABLE
    assert run.state["posted"] == [
        (ADDRESS, PEOPLE_TEST + "<@U0000000001> <@W0000000002>")
    ]
    # Ten, the shortest and the longest id among them, and one of them twice.
    ten = ["U00000", "W" + "9" * 20, *ELEVEN[2:10]]
    run = site.run("slack-mention", *ten, ten[0])
    assert run.returncode == 0, run.output
    assert run.last == PEOPLE_SET.format(count=10)
    assert path.read_text() == "".join(member + "\n" for member in ten)
    assert run.state["posted"][-1] == (
        ADDRESS,
        PEOPLE_TEST + " ".join(f"<@{member}>" for member in ten),
    )


def test_none_names_nobody_also_where_nobody_was_named(site: Site):
    site.set_address()
    path = site.set_people(USABLE)
    for _ in range(2):
        run = site.run("slack-mention", "--none")
        assert run.returncode == 0, run.output
        assert run.last == NOBODY
        assert not path.exists()
        assert site.secrets() == ["slack_webhook"]
        assert run.state["posted"] == []
    shutil.rmtree(site.base / "secret")
    run = site.run("slack-mention", "--none")
    assert run.returncode == 0, run.output
    assert run.last == NOBODY
    assert not (site.base / "secret").exists()


@pytest.mark.parametrize("arguments", [PEOPLE, ["--none"]], ids=["ids", "--none"])
def test_a_folder_in_the_place_of_the_people_is_refused_before_anything(
    site: Site, arguments: list[str]
):
    site.set_address()
    folder = site.base / "secret/slack_mention"
    folder.mkdir()
    run = site.run("slack-mention", *arguments)
    assert run.returncode == 1
    assert run.lines == [A_FOLDER]
    assert folder.is_dir() and list(folder.iterdir()) == []
    assert site.secrets() == ["slack_mention", "slack_webhook"]
    assert run.state["posted"] == [] and site.slack_calls(run) == []


def test_the_people_that_slack_mention_writes_are_those_that_status_reads(
    site: Site,
):
    # The rules of a usable list stand twice: in the command, and in the
    # reader of the runs and of status. What the one writes, the other takes.
    ten = ["U00000", "W" + "9" * 20, *ELEVEN[2:10]]
    run = site.run("slack-mention", *ten[:4], ten[1], *ten[4:])
    assert run.returncode == 0, run.output
    assert run.last == PEOPLE_SET_UNSENT.format(count=10)
    status = site.run("status")
    assert status.lines[8] == "Named in Slack: " + " ".join(ten)


def tell(site: Site, kind: str) -> tuple[Run, str]:
    """Make the run (or the command) that tells the team about KIND: the run,
    and its message as it is where nobody is named."""
    if kind == "refused":
        site.make_upload(curated_schema_version=2)
        return site.run("run", check="real"), message("refused")
    if kind == "put_back":
        return site.run("run", start_faults=["fail"]), message("put_back")
    if kind == "rehearsed put_back":
        rehearsed = message("put_back").replace("Website:", "Website (a rehearsal):")
        return site.run("run", "--rehearse-failure"), rehearsed
    if kind == "down":
        return site.run("run", every_start_fails=True), message("down")
    if kind == "cut":
        site.write("trying", f"{NEW}\n")
        return site.run("run"), message("cut")
    if kind == "named":
        named = site.run("run", bot_status=site.answer("..", site.workspace))
        return named, message("named")
    if kind == "reminder":
        site.write("STOPPED", note(site, "refused", reminded=NOW - 7 * DAY))
        return site.run("run"), message("reminder", "2027-01-15")
    if kind == "no_work":
        reason = "the site is not healthy"
        site.write(
            "could-not-work", f"count=23\nsince=2027-01-14T08:00:00Z\nreason={reason}\n"
        )
        return site.run("run", health="unhealthy"), message("no_work", reason)
    if kind == "done":
        return site.run("run"), message("done")
    site.install_timer(enabled=kind == "switched_off")
    if kind == "switched_on":
        on = "Website: test message. Automatic data updates are being switched on."
        return site.run("on"), on
    return site.run(
        "off"
    ), "Website: automatic data updates were switched off by a person."


NEED_A_PERSON = [
    "refused",
    "put_back",
    "rehearsed put_back",
    "down",
    "cut",
    "named",
    "reminder",
    "no_work",
]


@pytest.mark.parametrize("people", [True, False], ids=["people", "no file"])
@pytest.mark.parametrize(
    "kind", [*NEED_A_PERSON, "done", "switched_on", "switched_off"]
)
def test_the_messages_that_need_a_person_name_the_people(
    site: Site, kind: str, people: bool
):
    site.set_address()
    if people:
        site.set_people(USABLE)
    run, told = tell(site, kind)
    texts = [text for _, text in run.state["posted"]]
    if people and kind in NEED_A_PERSON:
        assert texts == [told + NAMED]
    else:
        # Where nobody is named, a message is as it was before people could be.
        assert texts == [told]
        assert "<@" not in texts[0]
    website = "Website (a rehearsal): " if kind == "rehearsed put_back" else "Website: "
    assert texts[0].startswith(website)


@pytest.mark.parametrize(
    "wrong",
    [
        "mode 644",
        "not root's",
        "a link to a usable file",
        "a folder of that name",
        "an id in small letters",
        "a mention of the whole channel",
        "eleven people",
        "comments only",
        "an empty file",
        "more than 2000 bytes",
        "a byte that is not ASCII",
        "a NUL",
        "another control character",
    ],
)
def test_a_file_of_people_that_cannot_be_used_names_no_one_and_stops_the_same(
    site: Site, wrong: str
):
    folder = site.base / "secret"
    if wrong == "mode 644":
        site.set_people(USABLE, mode=0o644)
    elif wrong == "not root's":
        site.set_people(USABLE, owner="nzgd_map:nzgd_map")
    elif wrong == "a link to a usable file":
        site.set_people(USABLE, name="people")
        (folder / "slack_mention").symlink_to("people")
    elif wrong == "a folder of that name":
        (folder / "slack_mention").mkdir(parents=True)
    else:
        site.set_people(
            {
                "an id in small letters": b"U0000000001\nu0000000001\n",
                "a mention of the whole channel": b"U0000000001\n<!channel>\n",
                "eleven people": "".join(f"{member}\n" for member in ELEVEN).encode(),
                "comments only": b"# the team\n\n# nobody yet\n",
                "an empty file": b"",
                "more than 2000 bytes": b"U0000000001\n#" + b"x" * 1987 + b"\n",
                "a byte that is not ASCII": b"U0000000001\n# caf\xc3\xa9\n",
                "a NUL": b"U0000000001\n\x00W0000000002\n",
                "another control character": b"U0000000001\n\x1b[1mW0000000002\n",
            }[wrong]
        )
    run = site.run("run", start_faults=["fail"])
    # The stop is what it is without the file: its last line, status and note.
    assert run.returncode == 1, run.output
    assert run.last == STOPPED + WORDS["put_back"]
    assert site.file("STOPPED") == note(site, "put_back")
    assert site.file("trying") is None
    assert site.untold() == [message("put_back") + NAMES_NO_ONE]
    untold = site.file("untold") or ""
    assert "<@" not in untold and "<!" not in untold
    status = site.run("status", now=NOW + 60)
    assert status.lines[8] == "Named in Slack: not usable"
    assert "channel" not in status.output


@pytest.mark.parametrize("size", [2000, 2001])
def test_a_file_of_people_may_hold_2000_bytes(site: Site, size: int):
    start = b"U0000000001\n#"
    site.set_people(start + b"x" * (size - len(start) - 1) + b"\n")
    assert (site.base / "secret/slack_mention").stat().st_size == size
    run = site.run("status")
    named = "U0000000001" if size == 2000 else "not usable"
    assert run.lines[8] == f"Named in Slack: {named}"


def test_a_file_of_people_may_hold_comments_blank_lines_and_windows_line_ends(
    site: Site,
):
    site.set_people(
        "# The people to name\r\n"
        "\n"
        "  U0000000001\t\r\n"
        "\t \r\n"
        "W0000000002 \r\n"
        "  # U0000000003, away\n"
        "U0000000001"
    )
    site.write("trying", f"{NEW}\n")
    run = site.run("run")
    assert run.last == STOPPED + WORDS["cut"]
    assert site.untold() == [message("cut") + NAMED]
    run = site.run("status", now=NOW + 60)
    assert run.lines[8] == "Named in Slack: U0000000001 W0000000002"


def test_status_says_who_is_named_and_changes_nothing(site: Site):
    path = site.set_people(USABLE)
    before = tree(site.base)
    run = site.run("status")
    assert run.lines[7:9] == [
        "Slack address: not set",
        "Named in Slack: U0000000001 W0000000002",
    ]
    assert tree(site.base) == before
    path.chmod(0o644)
    assert site.run("status").lines[8] == "Named in Slack: not usable"
    path.chmod(0o600)
    path.write_text("U0000000001\n<!channel>\n")
    run = site.run("status")
    assert run.lines[8] == "Named in Slack: not usable"
    assert "channel" not in run.output
    path.unlink()
    run = site.run("status")
    assert run.lines[8] == "Named in Slack: nobody"
    assert run.state["posted"] == []


def test_a_message_that_waits_keeps_the_people_it_was_made_with(site: Site):
    path = site.set_people("U0000000001\n")
    site.write("trying", f"{NEW}\n")
    assert site.run("run").last == STOPPED + WORDS["cut"]
    path.write_text("W0000000002\n")
    site.set_address()
    run = site.run("run", now=NOW + 3600)
    assert run.state["posted"] == [(ADDRESS, message("cut") + " (<@U0000000001>)")]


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


# ----------------------------------------------- status: what is, and no change

TOP = "Automatic updates: "
SERVES = f"The site serves: {OLD}"
BOT = f"The bot's last version: {NEW}"
FOLDER = "The folder of that version: "
NOTHING_WAITS = "Messages waiting for Slack: 0"


def assert_status(run: Run, *lines: str) -> None:
    """The lines of status, then `done:` with the first of them, and status 0."""
    assert run.returncode == 0, run.output
    assert run.lines == [*lines, f"done: {lines[0]}"], run.output


def test_status_says_what_is_and_changes_nothing(site: Site):
    site.install_timer()
    before = tree(site.base)
    run = site.run("status")
    assert_status(
        run,
        TOP + "off",
        "Last run: none yet",
        "Stopped: no",
        SERVES,
        BOT,
        FOLDER + str(site.upload),
        "Dealt with: none",
        "Slack address: not set",
        "Named in Slack: nobody",
        NOTHING_WAITS,
    )
    # Not even the state folder is made, and nothing is posted.
    assert not site.state_folder.exists()
    assert tree(site.base) == before
    assert run.state["posted"] == []

    # On, with a dealt-with version, an address, messages that wait, and hours.
    site.install_timer(enabled=True)
    site.set_address()
    site.write("seen", f"{LATER}\n")
    site.write("untold", "Website: one.\nWebsite: two.\n")
    site.write(
        "could-not-work",
        "count=3\nsince=2027-01-15T05:00:00Z\nreason=the site is not healthy\n",
    )
    before = tree(site.base)
    run = site.run("status")
    assert_status(
        run,
        TOP + "on",
        "Last run: none yet",
        "Stopped: no",
        SERVES,
        BOT,
        FOLDER + str(site.upload),
        f"Dealt with: {LATER}",
        "Slack address: set",
        "Named in Slack: nobody",
        "Messages waiting for Slack: 2",
        "Hours in a row without work: 3 (the site is not healthy)",
    )
    assert tree(site.base) == before
    assert run.state["posted"] == [] and site.slack_calls(run) == []

    # Stopped.
    site.write("STOPPED", note(site, "put_back"))
    before = tree(site.base)
    run = site.run("status")
    assert run.lines[2] == (
        f"Stopped: since {NOW_UTC}, {WORDS['put_back']}, version {NEW}; "
        f"to go on: sudo {site.base}/auto-update resume"
    )
    assert tree(site.base) == before


def test_status_without_a_timer_a_bot_or_a_state_folder(site: Site):
    run = site.run("status", bot_status="fail")
    assert_status(
        run,
        TOP + "not installed",
        "Last run: none yet",
        "Stopped: no",
        SERVES,
        "The bot's last version: could not be read",
        "Dealt with: none",
        "Slack address: not set",
        "Named in Slack: nobody",
        NOTHING_WAITS,
    )
    assert not site.state_folder.exists()
    # No hour is counted for a bot that cannot be read.
    site.write("STOPPED", note(site, "refused"))
    run = site.run("status", bot_status={"format": 1, "last_version": None})
    assert run.lines[4] == "The bot's last version: none yet"
    assert site.file("could-not-work") is None
    run = site.run("status", bot_status={"format": 2})
    assert run.lines[4] == "The bot's last version: could not be read"
    assert site.file("could-not-work") is None
    # Where the bot names no version, there is no folder to name.
    assert not [line for line in run.lines if line.startswith(FOLDER)]


@pytest.mark.parametrize(
    "named",
    [
        "a folder that is not there",
        "a name of another form",
        "a folder outside the bot's",
        "a workspace through a link to a name with a newline",
    ],
)
def test_status_names_the_folder_only_where_a_run_would_take_it(site: Site, named: str):
    run = site.run("status")
    assert run.lines[4:6] == [BOT, FOLDER + str(site.upload)]
    # What a run would stop on (step 5) cannot be used; nothing of it is shown.
    name, workspace = NEW, site.workspace
    if named == "a folder that is not there":
        workspace = site.bot / "builds" / "2027-01-10"
    elif named == "a name of another form":
        name = ".."
    elif named == "a folder outside the bot's":
        workspace = site.folder / "outside"
        write_sums(make_version(workspace / "upload" / NEW, NEW_BUILD))
    else:
        odd = site.bot / "builds" / "x\ny"
        shutil.copytree(site.upload, odd / "upload" / NEW)
        (site.bot / "builds" / "linked").symlink_to(odd)
        workspace = site.bot / "builds" / "linked"
    before = tree(site.base)
    run = site.run("status", bot_status=site.answer(name, workspace))
    assert run.lines[5] == FOLDER + "cannot be used", run.output
    assert str(workspace) not in run.output and "x\ny" not in run.output
    assert tree(site.base) == before
    assert not site.state_folder.exists()


def test_status_of_a_rehearsed_stop_and_of_an_address_that_is_not_usable(site: Site):
    site.set_address(mode=0o644)
    site.write("STOPPED", note(site, "put_back", rehearsal=True))
    run = site.run("status")
    assert run.lines[2] == (
        f"Stopped: since {NOW_UTC}, {WORDS['put_back']}, version {NEW} (a rehearsal); "
        f"to go on: sudo {site.base}/auto-update resume"
    )
    assert run.lines[7] == "Slack address: not usable"


def test_status_prints_no_line_that_was_written_into_a_file(site: Site):
    site.write(
        "STOPPED",
        "at=not a time\nkind=surprise\nversion=$(rm -rf x)\ngo_on=rm -rf /\n",
    )
    site.write("could-not-work", "count=2\nsince=x\nreason=<script>\n")
    site.write("last-run", "at=$(rm -rf x)\nended=<script>\n")
    run = site.run("status")
    assert run.lines[1] == (
        "Last run: a time that is not known, ended in a way that is not known"
    )
    assert run.lines[2] == (
        "Stopped: since a time that is not known, a kind of stop that is not "
        f"known, no version named; to go on: sudo {site.base}/auto-update resume"
    )
    assert (
        run.lines[-2] == "Hours in a row without work: 2 (a reason that is not known)"
    )
    assert "rm -rf" not in run.output and "script" not in run.output


def test_status_holds_no_hidden_file_against_the_state(site: Site):
    site.write(".seen.AbCd1234", "x\n")
    before = tree(site.base)
    run = site.run("status")
    assert run.returncode == 0
    assert tree(site.base) == before
    assert ".seen" not in run.output


# ------------------------------------------------------------------ on and off


def test_on_needs_the_timer_an_address_and_slack(site: Site):
    run = site.run("on")
    assert (
        run.last == "refused: the timer is not installed; install a release that has it"
    )
    assert run.returncode == 1
    site.install_timer()
    run = site.run("on")
    assert run.last == (
        f"refused: set the Slack address first: sudo {site.base}/auto-update slack-address"
    )
    assert run.returncode == 1
    site.set_address()
    run = site.run("on", slack="down")
    assert run.last == (
        "refused: Slack did not take the test message; automatic updates stay off"
    )
    assert f"Slack said: {DOWN}" in run.lines
    assert run.returncode == 1
    assert run.state["timer_enabled"] is False
    assert ["enable", "--now", TIMER] not in run.calls("systemctl")
    assert site.untold() == [] and not site.state_folder.exists()


def test_on_posts_the_test_message_and_switches_on(site: Site):
    site.install_timer()
    site.set_address()
    run = site.run("on")
    assert run.returncode == 0, run.output
    assert (
        run.last == "done: automatic updates are on; the next look is within the hour"
    )
    assert run.state["posted"] == [
        (
            ADDRESS,
            "Website: test message. Automatic data updates are being switched on.",
        )
    ]
    assert run.state["timer_enabled"] is True
    assert ["enable", "--now", TIMER] in run.calls("systemctl")
    assert not site.state_folder.exists()  # told directly, never through untold
    assert ADDRESS not in run.output


def test_the_timer_is_not_switched_on_before_the_message_was_taken(site: Site):
    site.install_timer()
    site.set_address()
    process = site.start("on", block={"slack": [1]})
    site.wait_until_blocked("slack", process)
    assert site.state()["timer_enabled"] is False
    site.release_block("slack")
    assert site.finish(process).returncode == 0
    assert site.state()["timer_enabled"] is True


def test_off_switches_off_also_when_slack_is_down(site: Site):
    run = site.run("off")
    assert (
        run.last
        == "refused: the timer is not installed; there is nothing to switch off"
    )
    site.install_timer(enabled=True)
    site.set_address()
    run = site.run("off", slack="down")
    assert run.returncode == 0, run.output
    assert run.last == "done: automatic updates are off"
    assert run.state["timer_enabled"] is False
    assert ["disable", "--now", TIMER] in run.calls("systemctl")
    assert f"The team was not told: {DOWN}" in run.lines
    # Kept nowhere: no later run sends it.
    assert not site.state_folder.exists()
    site.install_timer(enabled=True)
    run = site.run("off", slack="ok")
    assert run.state["posted"] == [
        (ADDRESS, "Website: automatic data updates were switched off by a person.")
    ]
    assert run.last == "done: automatic updates are off"
    # Without an address the switching off is the same.
    (site.base / "secret" / "slack_webhook").unlink()
    site.install_timer(enabled=True)
    run = site.run("off")
    assert run.last == "done: automatic updates are off"
    assert run.state["timer_enabled"] is False


# ---------------------------------------------------------------------- resume


def test_resume_tries_the_version_again(site: Site):
    site.make_upload(curated_schema_version=2)
    assert site.run("run", check="real").returncode == 1
    assert site.run("run", check="real", now=NOW + 3600).returncode == 0
    assert len(site.updates()) == 1
    run = site.run("resume")
    assert run.returncode == 0, run.output
    assert run.last == (
        f"done: automatic updates go on; {NEW} is tried again at the next look"
    )
    assert site.file("STOPPED") is None and site.file("trying") is None
    site.make_upload()
    run = site.run("run", now=NOW + 7200)
    assert run.last == DONE
    assert len(site.updates()) == 2


def test_resume_removes_trying_of_a_run_that_was_cut_short(site: Site):
    site.write("trying", f"{NEW}\n")
    assert site.run("run").returncode == 1
    assert site.run("resume").returncode == 0
    assert site.file("trying") is None and site.file("STOPPED") is None
    assert site.run("run").last == DONE


def test_resume_skip_awaits_the_next_version(site: Site):
    site.make_upload(curated_schema_version=2)
    assert site.run("run", check="real").returncode == 1
    run = site.run("resume", "--skip")
    assert run.returncode == 0, run.output
    assert run.last == (
        f"done: automatic updates go on; {NEW} is left out, and the next version is awaited"
    )
    assert site.file("seen") == f"{NEW}\n"
    assert site.file("STOPPED") is None and site.file("trying") is None
    run = site.run("run", now=NOW + 3600)
    assert run.last == f"done: nothing new; the bot's last version is {NEW}"
    assert len(site.updates()) == 1


def test_resume_without_a_stop_is_refused(site: Site):
    site.write("seen", f"{LATER}\n")
    for arguments in [("resume",), ("resume", "--skip")]:
        run = site.run(*arguments)
        assert run.returncode == 1
        assert run.last == "refused: automatic updates are not stopped"
    assert site.file("seen") == f"{LATER}\n"


def test_skip_needs_a_version(site: Site):
    stopped = note(site, "named", version="")
    site.write("STOPPED", stopped)
    site.write("trying", f"{NEW}\n")
    run = site.run("resume", "--skip")
    assert run.returncode == 1
    assert run.last == "refused: the note names no version to skip"
    assert site.file("STOPPED") == stopped and site.file("trying") == f"{NEW}\n"
    assert site.file("seen") is None
    # Without --skip a stop that names no version is mended all the same.
    run = site.run("resume")
    assert run.returncode == 0, run.output
    assert run.last == (
        "done: automatic updates go on; the bot's last version is looked at again "
        "at the next look"
    )
    assert site.file("STOPPED") is None


def test_resume_waits_for_no_run_and_changes_nothing_while_one_works(site: Site):
    stopped = note(site, "refused")
    site.write("STOPPED", stopped)
    with held(site.state_folder / ".lock"):
        run = site.run("resume")
    assert run.returncode == 1
    assert run.last == (
        "refused: a run works now; give the command again when it has ended"
    )
    assert site.file("STOPPED") == stopped


# ------------------------------------------------------------------ rehearsal


def assert_rehearsed(site: Site, run: Run, seen: str | None = None) -> None:
    """A rehearsal: there and back, a stop that says so, a message that says so."""
    assert run.returncode == 1, run.output
    assert run.last == STOPPED + WORDS["put_back"]
    assert site.updates() == [
        ["--read-group", GROUP, "--rehearse-failure", str(site.upload)]
    ]
    assert (
        f"failed: a rehearsal: the site was taken to {NEW} and put back; "
        f"it serves {OLD} again"
    ) in run.lines
    assert site.links() == {"current": OLD, "previous": EARLIER}
    assert run.state["mount"] == str(site.data / OLD)
    assert site.file("STOPPED") == note(site, "put_back", rehearsal=True)
    assert site.untold() == [
        message("put_back").replace("Website:", "Website (a rehearsal):", 1)
    ]
    assert site.file("trying") is None
    assert site.file("seen") == seen  # as it was: a rehearsal never writes it


def test_a_rehearsal_goes_there_and_back_and_stops(site: Site):
    run = site.run("run", "--rehearse-failure")
    assert_rehearsed(site, run)
    assert site.untold()[0].startswith("Website (a rehearsal): did not come up on ")


def test_a_rehearsal_of_a_version_that_was_dealt_with(site: Site):
    site.write("seen", f"{NEW}\n")
    run = site.run("run", "--rehearse-failure")
    assert_rehearsed(site, run, seen=f"{NEW}\n")


def test_a_rehearsal_of_what_the_site_serves_is_refused(site: Site):
    site.serve(NEW, NEW_BUILD)
    run = site.run("run", "--rehearse-failure")
    assert run.returncode == 1
    assert run.last == (
        f"refused: the site serves {NEW} already; go back first "
        "(update-data --back), then rehearse"
    )
    assert site.updates() == [] and run.restarts() == 0
    assert site.file("STOPPED") is None and site.file("seen") is None
    assert site.file("untold") is None


def test_a_rehearsal_does_nothing_where_a_run_is_stopped(site: Site):
    stopped = note(site, "refused")
    site.write("STOPPED", stopped)
    run = site.run("run", "--rehearse-failure")
    assert run.returncode == 0
    assert run.last == f"done: stopped since {NOW_UTC}; nothing was done"
    assert site.updates() == [] and site.file("STOPPED") == stopped


def test_after_a_rehearsal_resume_and_run_put_the_version_on(site: Site):
    assert_rehearsed(site, site.run("run", "--rehearse-failure"))
    assert site.run("resume").returncode == 0
    run = site.run("run", now=NOW + 3600)
    assert run.last == DONE
    assert site.links() == {"current": NEW, "previous": OLD}
    assert site.file("seen") == f"{NEW}\n"
    assert site.updates()[-1] == ["--read-group", GROUP, str(site.upload)]


# ------------------------------------- the fixes the review of the run asked for


def test_a_failure_before_trying_is_a_refusal_that_changed_nothing(site: Site):
    if os.geteuid() == 0:
        pytest.skip("a folder that root cannot write is not made here")
    assert site.run("run", health="unhealthy").returncode == 0  # makes .lock
    site.state_folder.chmod(0o555)
    try:
        run = site.run("run", health="unhealthy", now=NOW + 3600)
    finally:
        site.state_folder.chmod(0o755)
    assert run.returncode != 0
    assert run.last == (
        "refused: a step failed (see the lines above); nothing was changed"
    )
    assert site.updates() == []
    # Where trying cannot be written, nothing was changed either.
    (site.state_folder / "could-not-work").unlink()
    site.state_folder.chmod(0o555)
    try:
        run = site.run("run", health="healthy")
    finally:
        site.state_folder.chmod(0o755)
    assert run.returncode != 0
    assert "failed to create file" in run.output and "trying" in run.output
    assert run.last == (
        "refused: a step failed (see the lines above); nothing was changed"
    )
    assert site.updates() == [] and site.file("trying") is None


def test_a_hidden_file_that_a_kill_left_is_removed(site: Site):
    names = [".seen.AbCd1234", ".untold.zzzzZZZZ", ".could-not-work.01234567"]
    names += [".last-run.Zz09Zz09"]
    kept = [".other.AbCd1234", ".seen.short", ".seen.AbCd12345", "seen.AbCd1234"]
    for name in [*names, *kept]:
        site.write(name, "x\n")
    site.write(".lock", "")
    run = site.run("run")
    assert run.last == DONE
    left = sorted(path.name for path in site.state_folder.iterdir())
    assert left == sorted([".lock", "last-run", "seen", "untold", *kept])
    # Not where another run holds the lock: that run may be writing one.
    site.write(".seen.AbCd1234", "x\n")
    with held(site.state_folder / ".lock"):
        assert site.run("run").last == "done: another run works"
    assert (site.state_folder / ".seen.AbCd1234").exists()


def test_the_bot_is_given_an_environment_of_its_own_and_nothing_else_is(site: Site):
    site.set_address()
    site.make_upload(curated_schema_version=2)
    run = site.run("run", check="real", extra={"NZGD_TEST_LEAK": "root's variable"})
    assert run.last == STOPPED + WORDS["refused"]
    assert run.state["reset_env"] == ["timeout"]
    assert run.state["gex_leaked"] == [False]
    for call in run.calls("setpriv"):
        assert ("--reset-env" in call) == (str(site.gex) in call), call
    assert site.slack_calls(run) != []


def test_the_bot_leaves_a_child_that_holds_its_output_open(site: Site):
    # The orphan holds the output open for a minute: only the reader's time
    # limit (two seconds here) ends the wait before that.
    started = time.monotonic()
    run = site.run("run", bot_status="hang")
    assert_nothing_this_hour(site, run, UNREADABLE)
    assert time.monotonic() - started < 15


def test_the_release_that_does_not_run_is_said_before_the_data_lock(site: Site):
    site.unit.write_text(site.unit.read_text().replace(RELEASE_ID, "20261006"))
    with held(site.data / ".lock"):
        run = site.run("run")
    assert_nothing_this_hour(site, run, "this release is not the one that runs")


# ------------------------------------------------------------ fix round 1

LOOK = "; look at the state with: sudo {base}/auto-update status"


def test_an_interruption_of_off_after_the_switch_is_not_nothing_changed(site: Site):
    site.install_timer(enabled=True)
    site.set_address()
    process = site.start("off", block={"slack": [1]})
    site.wait_until_blocked("slack", process)
    assert site.state()["timer_enabled"] is False
    site.interrupt(process, "SIGINT", whom="the script")
    site.release_block("slack")
    run = site.finish(process)
    assert run.returncode == 128 + signal.SIGINT
    assert run.last == "failed: interrupted" + LOOK.format(base=site.base)


def test_a_timer_that_fails_to_switch_on_is_not_nothing_changed(site: Site):
    site.install_timer()
    site.set_address()
    run = site.run("on", timer_fails=True)
    assert run.returncode == 1
    assert run.last == (
        "failed: a step failed (see the lines above)" + LOOK.format(base=site.base)
    )
    assert "Job for nzgd_map-auto-update.timer failed." in run.output


def test_a_rehearsal_that_ends_down_is_not_called_a_rehearsal(site: Site):
    run = site.run("run", "--rehearse-failure", every_start_fails=True)
    assert_stopped(site, run, "down")
    assert site.file("STOPPED") == note(site, "down")
    assert "rehearsal=yes" not in site.file("STOPPED")
    assert "(a rehearsal)" not in run.output
    status = site.run("status")
    assert "(a rehearsal)" not in status.output


def test_a_rehearsal_where_the_site_really_fails_is_a_real_put_back(site: Site):
    run = site.run("run", "--rehearse-failure", start_faults=["fail"])
    assert_stopped(site, run, "put_back")
    assert "rehearsal=yes" not in site.file("STOPPED")
    assert site.untold() == [message("put_back")]


def test_a_rehearsal_that_meets_a_cut_short_update_says_so_without_the_label(
    site: Site,
):
    site.write("trying", f"{NEW}\n")
    run = site.run("run", "--rehearse-failure")
    assert_stopped(site, run, "cut")
    assert "rehearsal=yes" not in site.file("STOPPED")
    assert site.updates() == []


def test_resume_after_a_rehearsal_of_a_dealt_with_version_awaits_the_next(site: Site):
    site.write("seen", f"{NEW}\n")
    assert_rehearsed(site, site.run("run", "--rehearse-failure"), seen=f"{NEW}\n")
    run = site.run("resume")
    assert run.returncode == 0, run.output
    assert run.last == (
        f"done: automatic updates go on; {NEW} was dealt with before, "
        "and the next version is awaited"
    )
    assert site.file("seen") == f"{NEW}\n" and site.file("STOPPED") is None


def test_a_command_that_comes_back_does_not_go_on_into_a_run(site: Site):
    # As if status had lost its last line: the script must not fall through
    # into a run, which would put a version on.
    script = site.release / "auto-update.sh"
    end = '    auto_end "done: $auto_first" 0\n'
    text = script.read_text()
    assert text.count(end) == 1
    script.write_text(text.replace(end, "    return 0\n"))
    run = site.run("status")
    assert run.returncode != 0
    assert run.last == (
        "refused: a step failed (see the lines above); nothing was changed"
    )
    assert site.updates() == [] and len(run.state["gex_ran"]) == 1
    assert not site.state_folder.exists()


def test_the_messages_of_on_and_off_come_from_the_one_place(site: Site):
    text = (MANTLE / "auto-update.sh").read_text()
    assert 'auto_post "Website' not in text  # no literal message at a posting
    assert text.count("switched on.") == 1 and text.count("switched off by") == 1
    assert text.count("These people are named") == 1
    assert text.count("so this message names no one") == 1
