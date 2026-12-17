"""Hold the pages for the people who run the site to the scripts they describe.

docker/mantle/README.md must give every last line that update-data.sh,
install-public.sh, rollback-public.sh and data-lib.sh can end with, in its
fixed words, and no last line that nothing prints. The lines are read from the
scripts' text, so that a new ending without words on the page fails here. A
value that a script fills in ($update_version, ${NAME}, $1) is any word on
the page: VERSION, RELEASE, FOLDER. The lines that container-service.sh writes
to the journal are held to the guide in the same way.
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
SCRIPTS = ["update-data.sh", "install-public.sh", "rollback-public.sh", "data-lib.sh"]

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


def last_lines(script: Path) -> list[str]:
    """The last lines that SCRIPT can end with, from its text, comments left out."""
    found = []
    for line in script.read_text().splitlines():
        if not line.lstrip().startswith("#"):
            found += LAST_LINE.findall(line)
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
