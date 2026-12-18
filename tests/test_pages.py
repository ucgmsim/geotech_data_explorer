"""Hold the pages for the people who run the site to the scripts they describe.

docker/mantle/README.md must give every last line that update-data.sh,
install-public.sh, rollback-public.sh, data-lib.sh and auto-update.sh can end
with, in its fixed words, and no last line that nothing prints. The lines are
read from the scripts' text, so that a new ending without words on the page
fails here. A value that a script fills in ($update_version, ${NAME}, $1) is
any word on the page: VERSION, RELEASE, FOLDER. The lines that
container-service.sh writes to the journal are held to the guide in the same
way. Of auto-update.sh the guide also gives every message to the team's Slack
channel (and what ends one where the file of the people cannot be used), every
command that it accepts, every line that its status prints and every reason
for an hour without work, and the command with which it asks the bot (as a
person gives it by hand), and the link of its messages names a heading of the
guide.
"""

import ast
import os
import posixpath
import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
MANTLE = ROOT / "docker/mantle"
GUIDE = MANTLE / "README.md"
PAGES = [
    GUIDE,
    MANTLE / "web_apps-README.txt",
    ROOT / "docker/readme.md",
    ROOT / "readme.md",
    ROOT / "docs/data.md",
]
SCRIPTS = [
    "update-data.sh",
    "install-public.sh",
    "rollback-public.sh",
    "data-lib.sh",
    "auto-update.sh",
]
AUTO_UPDATE = MANTLE / "auto-update.sh"
# Where the guide gives the commands of auto-update: through the app's link.
AUTO_COMMAND = "sudo /mnt/new_data/web_apps/nzgd_map/auto-update"

# A last line, as a script writes it: in double quotes.
LAST_LINE = re.compile(r'"((?:refused|failed|done): [^"]*)"')
# A line that container-service.sh writes to the journal.
JOURNAL_LINE = re.compile(r'echo "([^"]*)" >&2')
# The header of the guide's table of those lines.
JOURNAL_TABLE = "| Line in the journal |"
# What a script fills in: $name, ${name}, $1, $*.
FILLED_IN = re.compile(r"\$\{[^}]*\}|\$(?:[A-Za-z_][A-Za-z0-9_]*|[0-9*@])")
# A line on a page that looks like a last line.
LOOKS_LAST = re.compile(r"(?:refused|failed|done): \S")
FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
CODE = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r"\]\(([^)\s]+)\)")
HEADING = re.compile(r"^#+ (.+)$", re.MULTILINE)
# A part of a path that the reader fills in: <version>, RELEASE, *.
PLACEHOLDER = re.compile(r"[<>*]|^[A-Z][A-Z0-9_]*$")
# A rule of .gitignore that keeps a folder out: "build/", "instance/*".
FOLDER_RULE = re.compile(r"/?([\w.-]+)/\*?")


# A value that auto-update.sh asks of one of its functions: $(auto_name "$x").
AUTO_CALL = re.compile(r'\$\((auto_\w+)(?: "[^"]*")?\)')
# A last line that auto-update.sh gives as the default of a word.
DEFAULT_LINE = re.compile(r'"\$\{1:-((?:refused|failed|done): [^}"]*)\}"')
# A last line that auto-update.sh only compares with (the start of what
# update-data ended with), never prints.
COMPARED = re.compile(r'(?:==|!=)\s*"(?:refused|failed|done): ')


def function_body(text: str, name: str) -> str:
    """The text of the shell function NAME in TEXT."""
    match = re.search(rf"^{name}\(\) \{{.*?^\}}", text, re.MULTILINE | re.DOTALL)
    assert match, f"{name} is not where the test expects it"
    return match.group(0)


def auto_values(text: str) -> dict[str, list[str]]:
    """The words that auto-update.sh puts into a last line where the line is
    built from parts: the kinds of stop, what the commands that changed
    something add, the reasons for nothing this hour, and what status says first.
    Empty for a script that builds none."""
    if "auto_stop_words() {" not in text:
        return {}
    stops = re.findall(
        r'^\s+\w+\) echo "([^"]*)" ;;$',
        function_body(text, "auto_stop_words"),
        re.MULTILINE,
    )
    look = re.search(r'echo "(; look at the state[^"]*)"', text)
    first = re.findall(r'auto_say "(Automatic updates: [^"$]*)"', text)
    reasons = re.findall(r'auto_nothing_this_hour "([^"]*)"', text)
    assert stops and look and len(first) == 3 and reasons
    return {
        "$auto_stop_words": stops,
        "$auto_look_at_state": ["", look.group(1)],
        "$auto_first": first,
        "this hour: $1": [f"this hour: {reason}" for reason in reasons],
    }


def expanded(line: str, values: dict[str, list[str]]) -> list[str]:
    """LINE as each last line that it stands for."""
    lines = [line]
    for token, words in values.items():
        lines = [
            seen.replace(token, word) if token in seen else seen
            for seen in lines
            for word in (words if token in seen else [""])
        ]
    return lines


def last_lines(script: Path) -> list[str]:
    """The last lines that SCRIPT can end with, from its text, comments left out.
    Where a line is built from parts (auto-update.sh), each of its forms."""
    text = script.read_text()
    values = auto_values(text)
    found = []
    for line in text.splitlines():
        if line.lstrip().startswith("#") or (values and COMPARED.search(line)):
            continue
        for seen in LAST_LINE.findall(AUTO_CALL.sub(r"$\1", line)):
            found += expanded(seen, values)
        if values:  # a line that is the default of a value: "${1:-done: ...}"
            found += DEFAULT_LINE.findall(line)
    return found


def as_pattern(line: str) -> re.Pattern[str]:
    """LINE as a pattern in which each filled-in value is any word."""
    parts = FILLED_IN.split(line)
    return re.compile(r"\S+".join(re.escape(part) for part in parts))


def app_refusals() -> list[re.Pattern[str]]:
    """The app's own refusals of a data folder, as check_data prints them."""
    tree = ast.parse((ROOT / "geotech_data_explorer/data.py").read_text())
    found = []
    for node in ast.walk(tree):
        if not (
            isinstance(node, ast.Call)
            and isinstance(node.func, ast.Name)
            and node.func.id == "DataError"
        ):
            continue
        words = node.args[0]
        pieces = words.values if isinstance(words, ast.JoinedStr) else [words]
        text = "".join(
            re.escape(piece.value) if isinstance(piece, ast.Constant) else r"\S+"
            for piece in pieces
        )
        found.append(re.compile("refused: " + text))
    return found


def journal_lines() -> list[str]:
    """What container-service.sh writes to the journal when something is wrong
    (its usage line is left out: systemd always calls it rightly)."""
    text = (MANTLE / "container-service.sh").read_text()
    return [
        line for line in JOURNAL_LINE.findall(text) if not line.startswith("Usage:")
    ]


def journal_table() -> list[str]:
    """The lines in the first column of the guide's table of journal lines."""
    text = GUIDE.read_text()
    assert JOURNAL_TABLE in text, "the guide has no table of the journal's lines"
    rows = text.split(JOURNAL_TABLE, 1)[1].split("\n\n", 1)[0]
    firsts = [row.split(" | ", 1)[0] for row in rows.splitlines()[2:]]
    return [span for first in firsts for span in CODE.findall(first)]


def fenced(page: Path) -> list[str]:
    """The text of each block of commands or output on PAGE."""
    return FENCE.findall(page.read_text())


def shown(page: Path) -> list[str]:
    """What PAGE shows as written: its spans in backticks, and each line of its
    blocks."""
    text = page.read_text()
    lines = [line.strip() for block in fenced(page) for line in block.splitlines()]
    return CODE.findall(FENCE.sub("", text)) + lines


def bundle_files() -> list[str]:
    """The files that install-public.sh requires in the folder it is staged in."""
    text = (MANTLE / "install-public.sh").read_text()
    names = []
    for array in ("install_executable", "install_readable"):
        match = re.search(rf"^{array}=\(([^)]*)\)", text, re.MULTILINE)
        assert match, f"{array} is not where the test expects it"
        names += match.group(1).split()
    return names


def named(name: str, text: str) -> bool:
    """Whether TEXT names the file NAME, alone or at the end of a path."""
    return re.search(rf"(?<![\w.-]){re.escape(name)}(?![\w.-])", text) is not None


@pytest.mark.parametrize("script", SCRIPTS)
def test_every_last_line_of_a_script_is_on_the_guide(script: str) -> None:
    lines = last_lines(MANTLE / script)
    assert lines, f"{script} has no last line"
    on_page = shown(GUIDE)
    missing = [
        line
        for line in lines
        if not any(as_pattern(line).fullmatch(seen) for seen in on_page)
    ]
    assert missing == []


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_no_page_gives_a_last_line_that_nothing_prints(page: Path) -> None:
    scripts = [*SCRIPTS, "make-release-files.sh"]
    known = [as_pattern(line) for name in scripts for line in last_lines(MANTLE / name)]
    known += app_refusals()
    unknown = [
        seen
        for seen in shown(page)
        if LOOKS_LAST.match(seen) and not any(p.fullmatch(seen) for p in known)
    ]
    assert unknown == []


def test_every_line_that_the_service_writes_when_it_fails_is_on_the_guide() -> None:
    lines = journal_lines()
    assert "Rootless Docker is not ready." in lines
    on_page = journal_table()
    for line in lines:
        assert any(as_pattern(line).fullmatch(seen) for seen in on_page), line
    for seen in on_page:
        assert any(as_pattern(line).fullmatch(seen) for line in lines), seen


def test_the_bundle_of_the_guide_holds_every_file_the_installer_needs() -> None:
    files = bundle_files()
    assert {"update-data.sh", "data-lib.sh", "image.tar.gz"} <= set(files)
    blocks = fenced(GUIDE)
    sums = [block for block in blocks if "> SHA256SUMS" in block]
    assert len(sums) == 1, "one command writes SHA256SUMS"
    # The files get into the bundle by a copy, or by the export of the image.
    placed = "\n".join(
        block
        for block in blocks
        if re.search(r"^\s*cp ", block, re.MULTILINE)
        or "export-tested-image.sh" in block
    )
    for name in files:
        if name != "SHA256SUMS":
            assert named(name, sums[0]), f"SHA256SUMS lacks {name}"
            assert named(name, placed), f"no command puts {name} in the bundle"


def repository_files() -> set[str]:
    """The repository's files and folders, as paths from its top. Git lists
    them where it is there; else they are read from the folder, without what is
    hidden or what .gitignore keeps out as a folder (such as instance/)."""
    try:
        listed = subprocess.run(
            ["git", "ls-files", "--cached", "--others", "--exclude-standard"],
            cwd=ROOT,
            capture_output=True,
            text=True,
            check=True,
        ).stdout.splitlines()
    except (OSError, subprocess.CalledProcessError):
        rules = (ROOT / ".gitignore").read_text().splitlines()
        ignored = {match[1] for rule in rules if (match := FOLDER_RULE.fullmatch(rule))}
        listed = []
        for folder, folders, files in os.walk(ROOT):
            folders[:] = [f for f in folders if f[0] != "." and f not in ignored]
            top = Path(folder).relative_to(ROOT)
            listed += [(top / name).as_posix() for name in files if name[0] != "."]
    found = set()
    for path in listed:
        parts = path.split("/")
        found.update("/".join(parts[:end]) for end in range(1, len(parts) + 1))
    return found


def anchors(page: Path) -> set[str]:
    """The anchors that GitHub gives the headings of PAGE."""
    return {
        re.sub(r"[^\w\- ]", "", heading.replace("`", "").lower()).replace(" ", "-")
        for heading in HEADING.findall(FENCE.sub("", page.read_text()))
    }


def repository_paths(page: Path) -> list[tuple[str, str]]:
    """Each path of the repository that PAGE names in backticks or links to, as
    a path from the repository's top, up to its first placeholder."""
    files = repository_files()
    here = page.parent.relative_to(ROOT).as_posix()

    def joined(*parts: str) -> str:
        return posixpath.normpath(posixpath.join(*parts))

    found = []
    for span in CODE.findall(FENCE.sub("", page.read_text())):
        if re.search(r"\s|://", span) or span[0] in "/~$-.":
            continue
        parts = span.rstrip("/").split("/")
        if joined(here, parts[0]) in files:
            folder = here
        elif parts[0] in files:
            folder = "."
        elif len(parts) == 1 and span.endswith((".sh", ".py", ".md")):
            folder = here  # a file of this folder, which is not there
        else:
            continue  # a path on the server, or a name that is not a file
        known = []
        for part in parts:
            if PLACEHOLDER.search(part):
                break
            known.append(part)
        found.append((span, joined(folder, *known)))
    for target in LINK.findall(page.read_text()):
        if not re.match(r"[a-z]+:|#", target):
            found.append((target, joined(here, target.split("#")[0])))
    return found


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_every_path_of_the_repository_that_a_page_names_is_there(page: Path) -> None:
    assert page.is_file()
    files = repository_files() | {"."}
    missing = [span for span, path in repository_paths(page) if path not in files]
    assert missing == []


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_every_link_to_a_heading_names_one_that_is_there(page: Path) -> None:
    wrong = []
    for target in LINK.findall(page.read_text()):
        path, _, anchor = target.partition("#")
        if anchor and not re.match(r"[a-z]+:", path):
            linked = (page.parent / path).resolve() if path else page
            if linked.suffix != ".md" or anchor not in anchors(linked):
                wrong.append(target)
    assert wrong == []


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_no_page_names_what_the_app_no_longer_reads(page: Path) -> None:
    text = page.read_text()
    for gone in ("uc_nzgd_v0p8p2", "NZGD_DATABASE_PATH", "LAST_NZGD_RETRIEVAL"):
        assert gone not in text, gone


def auto_messages() -> list[str]:
    """Every message that auto-update.sh sends to the team's channel, as Slack
    shows it: the words of its function auto_message, with the link as its
    text. The failure that a rehearsal makes is given as that rehearsal's. A
    message that asks for a person (the one that ends with the link) ends with
    the people it names ($people_named): it is given as it is where nobody is
    named, and the guide says once what comes after the link."""
    text = AUTO_UPDATE.read_text()
    body = function_body(text, "auto_message")
    stopped = re.search(r'stopped="([^"]*)"', body)
    link = re.search(r'auto_link="<[^|]*\|([^>]*)>"', text)
    website = re.search(r"^auto_website=(\w+)", text, re.MULTILINE)
    rehearsal = re.search(r'auto_website="(Website \(a rehearsal\))"', body)
    assert stopped and link and website and rehearsal
    found = []
    for kind, words in re.findall(r'^\s+(\w+)\) echo "(.*)" ;;$', body, re.MULTILINE):
        # The people are named after the link, and in no other message.
        ends = words.endswith("$auto_link$people_named")
        assert ("$auto_link" in words) == ends, kind
        assert words.count("$people_named") == words.count("$auto_link"), kind
        words = words.replace("$people_named", "")
        words = words.replace("$stopped", stopped[1]).replace("$auto_link", link[1])
        found.append(words.replace("$auto_website", website[1]))
        if kind == "put_back":
            found.append(words.replace("$auto_website", rehearsal[1]))
    assert len(found) == 12
    return found


def named_words() -> list[str]:
    """What auto-update.sh puts after the link of a message that asks for a
    person, where the file of the people cannot be used: a sentence in
    brackets, as Slack shows it."""
    body = function_body(AUTO_UPDATE.read_text(), "auto_message")
    found = re.findall(r'\bpeople_named=" (\(The file [^"$]*\))"', body)
    assert len(found) == 1
    return found


def auto_commands() -> list[str]:
    """Every command that auto-update.sh accepts, as its dispatch lists them:
    the name, and the option where it takes one."""
    text = AUTO_UPDATE.read_text()
    match = re.search(
        r'^case "\$#:\$auto_command:\$\{2:-\}" in\n(.*?)^esac',
        text,
        re.MULTILINE | re.DOTALL,
    )
    assert match, "the dispatch of auto-update.sh is not where the test expects it"
    found = []
    for count, name, option in re.findall(
        r"(\d|\*):([a-z-]+):(--[a-z-]+|\*)?", match.group(1)
    ):
        if "*" in (count, option):
            # Any number of arguments after the name: the ids of people.
            assert (count, option) == ("*", "*"), name
            found.append(f"{name} ID [ID ...]")
        else:
            found.append(" ".join(part for part in (name, option) if part))
    assert len(found) == 10
    return found


def test_every_message_to_the_team_is_on_the_guide() -> None:
    on_page = shown(GUIDE)
    missing = [
        message
        for message in auto_messages()
        if not any(as_pattern(message).fullmatch(seen) for seen in on_page)
    ]
    assert missing == []


def test_the_guide_says_what_ends_a_message_where_the_people_cannot_be_named() -> None:
    on_page = shown(GUIDE)
    assert [words for words in named_words() if words not in on_page] == []


def test_the_guide_says_whom_slack_mention_and_the_rehearsal_tell() -> None:
    text = GUIDE.read_text()
    # slack-mention posts its test message only where an address is set.
    rows = [
        line
        for line in text.splitlines()
        if line.startswith(f"| `{AUTO_COMMAND} slack-mention ID ")
    ]
    assert len(rows) == 1
    assert "sends a test message" in rows[0]
    assert "where a Slack address is set" in rows[0]
    # The people are named (step 3) before the rehearsal (step 4), whose
    # message then ends with their names: the step says so where it quotes it.
    steps = text.split("### Switching on for the first time", 1)[1]
    assert steps.index("**3. Name the people.**") < steps.index("**4. Rehearse**")
    quoted = "`Website (a rehearsal): did not come up on VERSION"
    after = steps.split(quoted, 1)[1].split("\n   Only this message", 1)[0]
    assert "names of the people of step 3" in after


def test_the_guide_gives_no_message_to_the_team_that_nothing_sends() -> None:
    known = [as_pattern(message) for message in auto_messages()]
    unknown = [
        seen
        for seen in shown(GUIDE)
        if seen.startswith("Website") and not any(p.fullmatch(seen) for p in known)
    ]
    assert unknown == []


def test_every_reason_for_an_hour_without_work_is_named_on_the_guide() -> None:
    text = AUTO_UPDATE.read_text()
    reasons = [
        reason.removeprefix("this hour: ")
        for reason in auto_values(text)["this hour: $1"]
    ]
    # A reason without a last line of its own: a run that ended with an error.
    reasons += re.findall(r'auto_count_hour "([^"$]+)"', text)
    assert len(reasons) == 8
    guide = GUIDE.read_text()
    assert [reason for reason in reasons if reason not in guide] == []


def status_lines() -> list[str]:
    """Every line that status prints, as the function auto_status says it."""
    body = function_body(AUTO_UPDATE.read_text(), "auto_status")
    found = [
        AUTO_CALL.sub(r"$\1", line) for line in re.findall(r'auto_say "([^"]*)"', body)
    ]
    assert len(found) == 18
    return found


def test_every_line_that_status_prints_is_on_the_guide() -> None:
    on_page = shown(GUIDE)
    missing = [
        line
        for line in status_lines()
        if not any(as_pattern(line).fullmatch(seen) for seen in on_page)
    ]
    assert missing == []


def test_every_command_that_auto_update_accepts_is_on_the_guide() -> None:
    on_page = shown(GUIDE)
    missing = [
        f"{AUTO_COMMAND} {command}"
        for command in auto_commands()
        if f"{AUTO_COMMAND} {command}" not in on_page
    ]
    assert missing == []


def bot_command() -> str:
    """The command with which auto-update.sh asks the bot for its status, as a
    person gives it by hand: with sudo, and the names GROUP, GEX and TOML in
    the place of the three settings."""
    body = function_body(AUTO_UPDATE.read_text(), "auto_ask_bot")
    match = re.search(r"\bsetpriv .*?--json", body, re.DOTALL)
    assert match, "auto_ask_bot asks the bot in another way"
    names = {
        '"$NZGD_MAP_BOT_GROUP"': "GROUP",
        '"$NZGD_MAP_BOT_GEX"': "GEX",
        '"$NZGD_MAP_BOT_TOML"': "TOML",
    }
    words = [names.get(word, word) for word in match[0].replace("\\\n", " ").split()]
    assert not [word for word in words if "$" in word or '"' in word], words
    return " ".join(["sudo", *words])


def test_the_guide_asks_the_bot_by_hand_as_the_script_does() -> None:
    command = bot_command()
    assert command.startswith("sudo setpriv --reuid nobody --regid GROUP ")
    on_page = shown(GUIDE)
    assert command in on_page
    # No other form of it, which could drift from the script's.
    assert [seen for seen in on_page if "setpriv" in seen and seen != command] == []


def test_the_link_in_the_messages_names_a_heading_of_the_guide() -> None:
    link = re.search(r'^auto_link="<([^|]*)\|', AUTO_UPDATE.read_text(), re.MULTILINE)
    assert link
    prefix = "https://github.com/ucgmsim/geotech_data_explorer/blob/main/"
    path, _, anchor = link[1].removeprefix(prefix).partition("#")
    assert link[1].startswith(prefix)
    assert (ROOT / path).resolve() == GUIDE.resolve()
    assert anchor in anchors(GUIDE)
