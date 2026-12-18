"""Stand-ins for the commands of the server, shared by the tests of the scripts.

The scripts run from copies under ``tmp_path``. Their ``PATH`` holds only the
stand-ins below and links to harmless real commands, so that a command without
a stand-in fails as "not found" and never reaches this computer's systemd or
Docker. The stand-ins keep their state in one file (in ``marshal``'s form,
which a stand-in reads faster than JSON). Each change of it, by a stand-in or
by the test, is made under the lock ``state.lock`` and written whole under
another name that is renamed over it: the test reads it without the lock, while
the stand-ins of a script that goes on in the background may change it.

- systemd starts the release whose unit was installed at the last
  ``daemon-reload``; a release of the new kind serves the folder that
  ``data/current`` of its base named at the start, one of the old kind (no
  ``NZGD_MAP_BASE`` in its ``deployment.env``) has no health address;
- Docker knows the images loaded into it, runs the app's own ``check_data``
  on the folder it is given (or answers for it quickly), and checks the form
  of every command;
- ``install`` and ``chown`` cannot give a file to root here: they note the
  owner they were asked for, and ``stat`` answers with it;
- ``setpriv`` runs its command as the test's user, but a path that the state
  calls ``unreadable`` cannot be read: as if the group had no right to read it;
- ``date`` tells the time that the state calls ``now`` (seconds);
- ``setpriv`` does not run ``python3 -I .../slack_post.py``: it reads the
  address and the text from standard input, notes the pair as ``posted`` where
  the state's ``slack`` is ``ok`` (as Slack taking it), checks that the group
  was ``nogroup``, and answers ``down`` with status 1 and a line that the
  real script writes (the state's ``slack_said``);
- ``setpriv`` takes ``--reset-env`` directly before ``--`` only, notes the
  command that was given it (``reset_env``), and then runs it with no
  variable but ``PATH``, ``NZGD_UPDATE_TEST_STATE`` and ``NZGD_TEST_RAN_AS``;
- ``systemctl`` knows the timer ``nzgd_map-auto-update.timer`` (``timer_installed``,
  ``timer_enabled``; ``timer_fails``: ``enable --now`` and ``disable --now``
  switch and then fail): ``is-enabled --quiet``, ``enable --now``, ``disable --now``;
  where the state names its file (``timer_unit``), it is installed where that
  file is there;
- ``systemd-analyze verify`` takes one unit file or more: it refuses a unit
  whose command cannot be run, or whose name the state's ``refused_units``
  lists;
- the bot's ``gex``, put at the path that a test names, answers
  ``bot status TOML --json`` with the state's ``bot_status``, and notes the
  group and the folder it ran with, and the descriptors it was given; where
  ``bot_status`` is ``deaf``, it ignores TERM and answers nothing for 30 seconds.
"""

import fcntl
import marshal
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

REPOSITORY = Path(__file__).resolve().parents[1]
MANTLE = REPOSITORY / "docker/mantle"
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
    "cat",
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
    "timeout",
]
# The commands that would reach the server, or that cannot work here without
# root: never the real ones. The scripts reach Docker only through sudo, so a
# bare "docker" is not found.
STAND_INS = [
    "chown",
    "curl",
    "date",
    "hostname",
    "id",
    "install",
    "journalctl",
    "mountpoint",
    "setpriv",
    "sleep",
    "ss",
    "stat",
    "sudo",
    "systemctl",
    "systemd-analyze",
]
JOURNAL = "(the stand-in journal of nzgd_map.service)"

STAND_IN = """\
# Each command a script gives starts one of these: it imports what is quick
# to import (json, re and pathlib are not), and the rest where it needs it.
import _signal
import fcntl
import marshal
import os
import sys
import time

# Ctrl-C ends a stand-in as it ends a real command: at once, without a trace;
# and, as a real command, it keeps ignoring it where its caller ignores it.
if _signal.getsignal(_signal.SIGINT) is _signal.default_int_handler:
    _signal.signal(_signal.SIGINT, _signal.SIG_DFL)
STATE = os.environ["NZGD_UPDATE_TEST_STATE"]
FOLDER = os.path.dirname(STATE)
OTHER_IMAGE = "sha256:" + "e" * 64
OTHER_BUILD = "2099-01-01T00:00:00Z-another"
FILES = ["curated.db", "site_context.db", "vs30_estimates.db"]
CHECK = [
    "run", "--rm", "--pull", "never", "--network", "none", "--user", "65534:33",
    "--mount", None, "--entrypoint", "python", None,
    "-m", "geotech_data_explorer.check_data", "/data", "--render",
]
SETTINGS = [
    "run", "--rm", "--pull", "never", "--network", "none", "--user", "65534:33",
    "--env-file", None, "--env", "GEOTECH_DATA_DIR=/data",
    "--mount", None, "--mount", None, "--mount", None,
    "--entrypoint", "python", None, "-c", None,
]
CONFIG = "/usr/local/var/geotech_data_explorer-instance/config.py"
STATUS = "{{.Image}} {{.State.Status}} {{.State.Health.Status}}"
LABELLED = '{{index .Config.Labels "org.quakecore.nzgd-map.service"}} ' + STATUS
MOUNTS = '{{range .Mounts}}{{if eq .Destination "/data"}}{{.Source}}{{end}}{{end}}'
HEALTH = "http://127.0.0.1:7777/nzgd/health"
USERS = {"root": 0, "nzgd_map": 1010}
GROUPS = {"root": 0, "nzgd_map": 1011}
command = os.path.basename(sys.argv[0])
args = sys.argv[1:]


def change(update):
    # Two runs can call stand-ins at once: one change of the state at a time.
    # The new state is written whole under another name, and renamed over the
    # old: the test reads the state without the lock, and must never find a
    # file that is empty or half written.
    with open(f"{STATE}.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        with open(STATE, "rb") as stream:
            state = marshal.load(stream)
        result = update(state)
        with open(f"{STATE}.new", "wb") as stream:
            marshal.dump(state, stream)
        os.replace(f"{STATE}.new", STATE)
    return result


def record(state):
    state["calls"].append([command, *args])
    return state


def unexpected():
    change(lambda state: state["unexpected"].append([command, *args]))
    print(f"stand-in {command}: unexpected call {args}", file=sys.stderr)
    sys.exit(99)


def read(path):
    with open(path) as stream:
        return stream.read()


def build_of(folder):
    import sqlite3

    path = os.path.realpath(os.path.join(folder, "curated.db"))
    uri = f"file:{path}?mode=ro&immutable=1"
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
    open(os.path.join(FOLDER, f"blocked-{name}-{number}"), "w").close()
    deadline = time.monotonic() + 20
    while not os.path.exists(os.path.join(FOLDER, f"go-{name}-{number}")):
        if time.monotonic() > deadline:
            sys.exit(f"stand-in {name}: nobody let call {number} go on")
        time.sleep(0.005)


def of_form(form, given):
    return len(given) == len(form) and all(
        expected is None or expected == found for expected, found in zip(form, given)
    )


def mounted(mount, target):
    head, tail = "type=bind,source=", f",target={target},readonly"
    if not (mount.startswith(head) and mount.endswith(tail)):
        unexpected()
    return mount[len(head):-len(tail)]


def check(state, args):
    if not of_form(CHECK, args):
        unexpected()
    folder, image = mounted(args[9], "/data"), args[12]
    if image not in state["images"]:
        unexpected()

    def note(state):
        state["checked"].append(folder)
        state["checked_images"].append(image)

    change(note)
    wait_if_asked("check")
    if state["check"] == "cannot run":
        print("docker: Error response from daemon: the stand-in cannot start it.",
              file=sys.stderr)
        sys.exit(125)
    if state["check"] == "ok":
        print(f"ok: build {build_of(folder)} (a stand-in's answer)")
        return
    import subprocess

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


def settings(state, args):
    # The installer's check of the settings: its form, and what it is given.
    if not of_form(SETTINGS, args):
        unexpected()
    folder = mounted(args[13], "/data")
    stations = mounted(args[15], "/stations/geonet.ll")
    config = mounted(args[17], CONFIG)
    image = args[20]
    secret = read(args[9]).splitlines()
    if (
        image not in state["images"]
        or not all(os.path.isfile(os.path.join(folder, name)) for name in FILES)
        or not os.path.isfile(stations)
        or not os.path.isfile(config)
        or not any(line.startswith("SECRET_KEY=") for line in secret)
    ):
        unexpected()
    change(lambda state: state["settings_checked"].append([folder, image]))
    if state["settings"] == "fail":
        print("AssertionError (the stand-in's answer)", file=sys.stderr)
        sys.exit(1)
    print("Production settings readable; 1 GeoNet stations loaded.")


def inspect(state, form):
    if not state["active"]:
        print("Error: No such container: nzgd_map.service", file=sys.stderr)
        sys.exit(1)

    def poll(state):
        if state["starting_polls"]:
            state["starting_polls"] -= 1
            return "starting"
        return state["health"]

    if form == STATUS:
        print(f"{state['running_image']} running {change(poll)}")
    elif form == LABELLED:
        print(f"nzgd_map.service {state['running_image']} running {change(poll)}")
    elif form == MOUNTS:
        print(state["mount"])
    else:
        unexpected()


def release_of(text):
    # The deployment.env of the release whose container-service.sh a unit runs.
    import re

    found = re.search(r"^ExecStart=(\\S+)/container-service\\.sh run$", text or "", re.M)
    if not found:
        return None
    values = {}
    for line in read(os.path.join(found[1], "deployment.env")).splitlines():
        if "=" in line and not line.startswith("#"):
            key, value = line.split("=", 1)
            values[key] = value
    return values


def start(state):
    # systemd starts the unit it read at the last daemon-reload.
    release = release_of(state["loaded_unit"])
    state["active"] = False
    if release is None:
        return 1
    base = release.get("NZGD_MAP_BASE")
    link = os.path.join(base, "data", "current") if base else None
    state["restarts"].append(os.readlink(link) if link and os.path.islink(link) else None)
    state["starts"].append(release["NZGD_MAP_RELEASE_ID"])
    fault = state["start_faults"].pop(0) if state["start_faults"] else "none"
    if state["every_start_fails"]:
        fault = "fail"
    image = release["NZGD_MAP_IMAGE_ID"]
    folder = os.path.realpath(link) if link else ""
    if fault == "fail" or image not in state["images"] or (link and not os.path.isdir(folder)):
        return 1
    state["active"] = True
    state["kind"] = "new" if base else "old"
    state["health"] = "unhealthy" if fault == "unhealthy" else "healthy"
    state["running_image"] = OTHER_IMAGE if fault == "other image" else image
    state["starting_polls"] = 2 if fault == "slow" else 0
    if fault != "stale mount":
        state["mount"] = folder
    if not base:
        state["build"] = None
    else:
        state["build"] = OTHER_BUILD if fault == "other build" else build_of(state["mount"])
    return 0


def copy(state, source, target):
    wait_if_asked("cp")
    with open(source, "rb") as stream:
        data = stream.read()
    if state["cp"] == "half":
        with open(target, "wb") as stream:
            stream.write(data[: len(data) // 2])
        print(f"cp: error writing '{target}': No space left on device", file=sys.stderr)
        sys.exit(1)
    if state["cp"] == "damage" and os.path.basename(source) == "curated.db":
        # A page of zeros in the middle: SQLite's own check finds it.
        middle = len(data) // 2 // 4096 * 4096
        data = data[:middle] + bytes(4096) + data[middle + 4096:]
    with open(target, "wb") as stream:
        stream.write(data)


def note_owner(paths, owner):
    # Root's files cannot be made here: note who was to own them.
    found = [os.stat(path) for path in paths]

    def note(state):
        for item in found:
            state["owners"][f"{item.st_dev}:{item.st_ino}"] = owner

    change(note)


def install(state):
    # The real install does the work, without the owner, which is noted.
    wait_if_asked("install")
    real, owner, group, directory, folder, operands = [state["install"]], "", "", False, None, []
    position = 0
    while position < len(args):
        given = args[position]
        if given == "--":
            operands += args[position + 1:]
            break
        if given in ["-o", "-g", "-m", "-t"]:
            value = args[position + 1]
            if given == "-o":
                owner = value
            elif given == "-g":
                group = value
            else:
                real += [given, value]
                folder = value if given == "-t" else folder
            position += 2
        elif given == "-d":
            directory = True
            real.append(given)
            position += 1
        else:
            unexpected()
    if not owner or not group or not operands:
        unexpected()
    import subprocess

    done = subprocess.run([*real, "--", *operands], check=False)
    if done.returncode:
        sys.exit(done.returncode)
    if directory:
        made = operands
    elif folder:
        made = [os.path.join(folder, os.path.basename(name)) for name in operands]
    else:
        made = operands[-1:]
    note_owner(made, f"{owner}:{group}")


def describe(path):
    import stat

    found = os.lstat(path)
    owner = state["owners"].get(f"{found.st_dev}:{found.st_ino}")
    if owner:
        user, group = owner.split(":")
        uid, gid = USERS[user], GROUPS[group]
    else:
        uid, gid = found.st_uid, found.st_gid
    if stat.S_ISLNK(found.st_mode):
        kind = "symbolic link"
    elif stat.S_ISDIR(found.st_mode):
        kind = "directory"
    elif stat.S_ISREG(found.st_mode):
        kind = "regular file" if found.st_size else "regular empty file"
    else:
        kind = "other"
    return f"{uid} {gid} {stat.S_IMODE(found.st_mode):o} {kind}"


def setpriv(state, args):
    # setpriv --reuid nobody --regid GROUP --clear-groups [--reset-env] -- COMMAND...
    # --reset-env only directly before the "--": the bot's command is given it.
    if not (
        len(args) > 6
        and args[:3] == ["--reuid", "nobody", "--regid"]
        and args[4] == "--clear-groups"
    ):
        unexpected()
    reset = args[5] == "--reset-env"
    if args[5 + reset] != "--":
        unexpected()
    group, command = args[3], args[6 + reset:]
    if not command:
        unexpected()
    change(lambda state: state["groups_asked"].append(group))
    if reset:
        change(lambda state: state["reset_env"].append(os.path.basename(command[0])))
    if any(os.path.basename(given) == "slack_post.py" for given in command):
        # Only the one expected call; anything else must never reach Slack.
        if not (len(command) == 3 and command[:2] == ["python3", "-I"]
                and os.path.basename(command[2]) == "slack_post.py"):
            unexpected()
        post(state, group)
        return
    unreadable = {os.path.realpath(path) for path in state["unreadable"]}
    for given in command[1:]:
        if os.path.realpath(given) in unreadable:
            print(f"cat: {given}: Permission denied", file=sys.stderr)
            sys.exit(1)
    # A stand-in that the command starts can tell that it runs with GROUP's
    # rights. With --reset-env the child keeps only what the stand-ins need.
    kept = {**os.environ, "NZGD_TEST_RAN_AS": group}
    if reset:
        keep = ("PATH", "NZGD_UPDATE_TEST_STATE", "NZGD_TEST_RAN_AS")
        kept = {name: value for name, value in kept.items() if name in keep}
    os.execvpe(command[0], command, kept)


def post(state, group):
    # The posting of one message, which is not run: Slack is not reached.
    if group != "nogroup":
        unexpected()
    wait_if_asked("slack")
    address, _, text = sys.stdin.read().partition("\\n")
    if state["slack"] == "down":
        print(state["slack_said"], file=sys.stderr)
        sys.exit(1)
    change(lambda state: state["posted"].append((address, text.removesuffix("\\n"))))


def bot_status(state):
    # The bot's gex: it notes the group it ran with (none where root ran it),
    # the folder it ran in, and the descriptors it was given beyond the first
    # three. As a real program, it ends at once where its reader went away.
    _signal.signal(_signal.SIGPIPE, _signal.SIG_DFL)
    given = []
    for descriptor in range(3, 256):
        try:
            os.fstat(descriptor)
        except OSError:
            continue
        given.append(descriptor)
    ran = [os.environ.get("NZGD_TEST_RAN_AS"), os.getcwd(), given]
    change(lambda state: state["gex_ran"].append(ran))
    leaked = "NZGD_TEST_LEAK" in os.environ
    change(lambda state: state["gex_leaked"].append(leaked))
    wait_if_asked("gex")
    answer = state["bot_status"]
    if answer == "deaf":
        # gex does not hear TERM, and answers nothing for half a minute: only
        # a KILL ends it sooner.
        _signal.signal(_signal.SIGTERM, _signal.SIG_IGN)
        time.sleep(30)
        return
    if answer == "hang":
        # gex ends, but a child it left holds its output open for a while.
        if os.fork() == 0:
            os.dup2(os.open(os.devnull, os.O_WRONLY), 2)
            # It keeps the output open (and writes blanks into it) for a minute at
            # most; it ends at once where the reader is gone, as a test ends.
            end = time.monotonic() + 60
            while time.monotonic() < end:
                os.write(1, b" ")
                time.sleep(0.2)
            os._exit(0)
        return
    if answer == "fail":
        print("Error: the bot's memory cannot be read (a stand-in's answer)",
              file=sys.stderr)
        sys.exit(1)
    if answer == "garbage":
        print("this is not JSON {")
        return
    import json

    print(json.dumps(answer))


def journal(state):
    link = os.path.join(state["base"], "data", "current")
    try:
        unit = release_of(read(state["unit"]))
    except OSError:
        unit = None

    def note(state):
        state["journal_saw"].append(os.readlink(link) if os.path.islink(link) else None)
        state["journal_unit"].append(unit["NZGD_MAP_RELEASE_ID"] if unit else None)

    change(note)
    print("(the stand-in journal of nzgd_map.service)")


def docker(state, args):
    if args[:1] == ["run"] and "-m" in args:
        check(state, args)
    elif args[:1] == ["run"] and "-c" in args:
        settings(state, args)
    elif args[:3] == ["container", "inspect", "--format"] and args[4:] == ["nzgd_map.service"]:
        inspect(state, args[3])
    elif args == ["container", "inspect", "nzgd_map.service"]:
        if not state["active"]:
            print("Error: No such container: nzgd_map.service", file=sys.stderr)
            sys.exit(1)
        print("[{}]")
    elif args[:4] == ["image", "inspect", "--format", "{{.Id}}"] and len(args) == 5:
        if args[4] not in state["images"]:
            print(f"Error: No such image: {args[4]}", file=sys.stderr)
            sys.exit(1)
        print(args[4])
    elif args[:2] == ["image", "inspect"] and len(args) == 3:
        sys.exit(0 if args[2] in state["images"] else 1)
    elif args == ["image", "load"]:
        wait_if_asked("load")
        image = sys.stdin.read().strip()
        change(lambda state: state["images"].append(image))
        print(f"Loaded image ID: {image}")
    elif args == ["image", "ls", "--no-trunc", "--format", "{{.ID}}"]:
        print("\\n".join(state["images"]))
    elif args == ["info", "--format", "Rootless Docker data: {{.DockerRootDir}}"]:
        print("Rootless Docker data: /home/nzgd_map/.local/share/docker")
    else:
        unexpected()


def timer(state, args):
    # The timer of automatic updates: installed, and enabled or not.
    installed = state["timer_installed"]
    if state["timer_unit"]:
        installed = os.path.exists(state["timer_unit"])
    if not installed:
        print("Failed to get unit file state for nzgd_map-auto-update.timer: "
              "No such file or directory", file=sys.stderr)
        sys.exit(1)
    if args == ["is-enabled", "--quiet"]:
        sys.exit(0 if state["timer_enabled"] else 1)
    elif args in (["enable", "--now"], ["disable", "--now"]):
        on = args[0] == "enable"
        change(lambda state: state.update(timer_enabled=on))
        if state["timer_fails"]:
            # --now: the switch was made, and the start (or stop) failed.
            print("Job for nzgd_map-auto-update.timer failed.", file=sys.stderr)
            sys.exit(1)
    else:
        unexpected()


def systemctl(state, args):
    unit = state["unit"]
    if args in (["restart", "nzgd_map.service"], ["start", "nzgd_map.service"]):
        wait_if_asked(args[0])
        if change(start):
            print("Job for nzgd_map.service failed.", file=sys.stderr)
            sys.exit(1)
    elif args == ["stop", "nzgd_map.service"]:
        wait_if_asked("stop")
        change(lambda state: state.update(active=False))
    elif args == ["daemon-reload"]:
        text = read(unit) if os.path.exists(unit) else None
        change(lambda state: state.update(loaded_unit=text))
    elif args == ["enable", "nzgd_map.service"]:
        if not os.path.exists(unit):
            print("Failed to enable unit: Unit file nzgd_map.service does not exist.",
                  file=sys.stderr)
            sys.exit(1)
        change(lambda state: state.update(enabled=True))
    elif args == ["disable", "--quiet", "nzgd_map.service"]:
        change(lambda state: state.update(enabled=False))
    elif args == ["reset-failed", "nzgd_map.service"]:
        pass
    elif args == ["is-active", "--quiet", "nzgd_map.service"]:
        sys.exit(0 if state["active"] else 3)
    elif args == ["is-enabled", "--quiet", "nzgd_map.service"]:
        if not os.path.exists(unit):
            # Some versions of systemd say so, --quiet or not.
            print("Failed to get unit file state for nzgd_map.service: "
                  "No such file or directory", file=sys.stderr)
            sys.exit(1)
        sys.exit(0 if state["enabled"] else 1)
    elif args == ["show", "nzgd_map.service", "-p", "DropInPaths", "--value"]:
        print(state["drop_ins"])
    elif args[-1:] == ["nzgd_map-auto-update.timer"]:
        timer(state, args[:-1])
    else:
        unexpected()


state = change(record)
through_sudo = ["-u", "nzgd_map", "docker", "--host", "unix:///run/user/1010/docker.sock"]
if command == "id" and args == ["-u"]:
    print(state["uid"])
elif command == "id" and args in (["-u", "nzgd_map"], ["-g", "nzgd_map"]):
    print(state["account"][0 if args[0] == "-u" else 1])
elif command == "hostname" and args == ["-s"]:
    print(state["hostname"])
elif command == "sudo" and args[:5] == through_sudo:
    docker(state, args[5:])
elif command == "systemctl":
    systemctl(state, args)
elif command == "systemd-analyze" and args[:1] == ["verify"] and len(args) >= 2:
    import re

    for unit in args[1:]:
        if os.path.basename(unit) in state["refused_units"]:
            print(f"{os.path.basename(unit)}: the stand-in refuses it.", file=sys.stderr)
            sys.exit(1)
        for path in re.findall(r"^Exec\\w+=-?(\\S+)", read(unit), re.M):
            if not os.access(path, os.X_OK):
                print(f"{path} is not executable.", file=sys.stderr)
                sys.exit(1)
elif command == "mountpoint" and args[:1] == ["-q"] and len(args) == 2:
    sys.exit(0 if args[1] in state["mount_points"] else 32)
elif command == "ss" and args == ["-H", "-ltn", "sport = :7777"]:
    if state["active"] or state["port_used"]:
        print("LISTEN 0 4096 0.0.0.0:7777 0.0.0.0:*")
elif command == "curl" and args[-1:] == [HEALTH]:
    if not state["active"]:
        print("curl: (7) Failed to connect to 127.0.0.1 port 7777", file=sys.stderr)
        sys.exit(7)
    if state["kind"] == "old":
        print("curl: (22) The requested URL returned error: 404", file=sys.stderr)
        sys.exit(22)
    # The test may ask the first requests to be refused. curl tries again by
    # itself, as often as --retry says, where --retry-all-errors lets it do so
    # after a refusal; its wait between the tries is left out here.
    tries = 1
    if "--retry" in args and "--retry-all-errors" in args:
        tries += int(args[args.index("--retry") + 1])

    def refuse(state):
        refused = min(state["failing_requests"], tries)
        state["failing_requests"] -= refused
        return refused

    if change(refuse) == tries:
        print("curl: (7) Failed to connect to 127.0.0.1 port 7777", file=sys.stderr)
        sys.exit(7)
    import json

    print(json.dumps({"status": "ok", "build_id": state["build"]}))
elif command == "journalctl" and args == [
    "-u", "nzgd_map.service", "-n", "40", "--no-pager"
]:
    journal(state)
elif command == "chown" and args[:1] == ["--"] and len(args) > 2:
    note_owner(args[2:], args[1])
elif command == "stat" and args[:3] == ["-c", "%u %g %a %F", "--"] and len(args) == 4:
    print(describe(args[3]))
elif command == "install":
    install(state)
elif command == "sleep":
    pass
elif command == "date" and args == ["+%s"]:
    print(state["now"])
elif command == "date" and args == ["-u", "+%Y-%m-%dT%H:%M:%SZ"]:
    print(time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(state["now"])))
elif command == "gex" and args[:2] == ["bot", "status"] and args[3:] == ["--json"] \
        and len(args) == 4:
    bot_status(state)
elif command == "setpriv":
    setpriv(state, args)
elif command in state["pass_through"]:
    # Recorded above; the real command does the work, once the test lets it.
    wait_if_asked(command)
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


def tree(folder: Path) -> dict[str, tuple[int, int, int, str]]:
    """Every entry under a folder, with its mode, size, time and link target."""
    found = {}
    for path in [folder, *sorted(folder.rglob("*"))]:
        item = path.lstat()
        target = os.readlink(path) if path.is_symlink() else ""
        found[str(path.relative_to(folder))] = (
            item.st_mode,
            item.st_size,
            item.st_mtime_ns,
            target,
        )
    return found


@dataclass
class Run:
    """What a run of a script said and did."""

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


def links(data: Path) -> dict[str, str | None]:
    """What data/current and data/previous name (None: no link)."""
    return {
        name: os.readlink(data / name) if (data / name).is_symlink() else None
        for name in ["current", "previous"]
    }


class Machine:
    """The stand-ins of one test, the folder they live in, and their state."""

    def __init__(self, folder: Path, **state: object) -> None:
        self.folder = folder
        self.bin = folder / "bin"
        self.make_bin()
        self.state_path = folder / "state"
        self.state_path.write_bytes(
            marshal.dumps(
                {
                    "calls": [],
                    "unexpected": [],
                    "uid": "0",
                    "hostname": "mantle",
                    "account": ["1010", "1011"],
                    "python": sys.executable,
                    "repository": str(REPOSITORY),
                    "install": shutil.which("install", path="/usr/bin:/bin"),
                    "active": True,
                    "kind": "new",
                    "health": "healthy",
                    "running_image": "",
                    "mount": "",
                    "build": None,
                    "starting_polls": 0,
                    "failing_requests": 0,
                    "start_faults": [],
                    "every_start_fails": False,
                    "restarts": [],
                    "starts": [],
                    "checked": [],
                    "checked_images": [],
                    "settings_checked": [],
                    "settings": "ok",
                    "check": "ok",
                    "cp": "copy",
                    "block": {},
                    "started": {},
                    "pass_through": {},
                    "journal_saw": [],
                    "journal_unit": [],
                    "images": [],
                    "owners": {},
                    "enabled": True,
                    "timer_installed": False,
                    "timer_fails": False,
                    "timer_enabled": False,
                    "timer_unit": "",
                    "refused_units": [],
                    "reset_env": [],
                    "gex_leaked": [],
                    "drop_ins": "",
                    "mount_points": [],
                    "port_used": False,
                    "unreadable": [],
                    "groups_asked": [],
                    # 2027-01-15T08:00:00Z
                    "now": 1800000000,
                    "bot_status": "fail",
                    "gex_ran": [],
                    "posted": [],
                    "slack": "ok",
                    "slack_said": "Slack did not take the message (HTTP status 503).",
                    "unit": "",
                    "loaded_unit": None,
                    "base": "",
                    **state,
                }
            )
        )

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
        self.stand_in_at(self.bin / name)

    @staticmethod
    def stand_in_at(path: Path) -> None:
        """Put the stand-in at PATH; it acts as the command of PATH's name."""
        path.parent.mkdir(parents=True, exist_ok=True)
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
        """Change the state as a stand-in does: under its lock, so that no
        change of a stand-in at the same time is lost, and written whole."""
        with open(f"{self.state_path}.lock", "w") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            state = marshal.loads(self.state_path.read_bytes())
            state.update(options)
            new = self.state_path.with_name(f"{self.state_path.name}.new")
            new.write_bytes(marshal.dumps(state))
            os.replace(new, self.state_path)

    def state(self) -> dict:
        # No lock: every change renames a whole state over the file.
        return marshal.loads(self.state_path.read_bytes())

    def environment(self, extra: dict[str, str] | None = None) -> dict[str, str]:
        return {
            "PATH": str(self.bin),
            "NZGD_UPDATE_TEST_STATE": str(self.state_path),
            **(extra or {}),
        }

    def result(self, returncode: int, output: str) -> Run:
        run = Run(returncode, output, self.state())
        assert "command not found" not in output, output
        assert not run.state["unexpected"], run.state["unexpected"]
        return run

    def execute(
        self,
        command: list[str],
        *,
        cwd: Path | None = None,
        extra: dict[str, str] | None = None,
        input: str | None = None,
        **options: object,
    ) -> Run:
        """Run a script to its end; its output is standard output and error."""
        self.set(**options)
        done = subprocess.run(
            command,
            input=input,
            env=self.environment(extra),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            timeout=60,
            check=False,
            cwd=cwd or self.folder,
        )
        return self.result(done.returncode, done.stdout)

    def launch(
        self, command: list[str], *, cwd: Path | None = None, **options: object
    ) -> subprocess.Popen:
        """Start a script in a session of its own, as a terminal would."""
        self.set(**options)
        return subprocess.Popen(
            command,
            env=self.environment(),
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            cwd=cwd or self.folder,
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

    def interrupt(
        self, process: subprocess.Popen, name: str, whom: str = "the whole run"
    ) -> None:
        """Send a signal to the script alone, or to every process of its run."""
        number = getattr(signal, name)
        if whom == "the script":
            os.kill(process.pid, number)
        else:
            os.killpg(process.pid, number)

    def owner(self, path: Path) -> str | None:
        """The owner that install or chown was asked to give to PATH."""
        found = path.stat()
        return self.state()["owners"].get(f"{found.st_dev}:{found.st_ino}")
