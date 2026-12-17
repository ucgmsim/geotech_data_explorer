"""Hold the pages for the people who run the site to the scripts they describe.

docker/mantle/README.md must give every last line that update-data.sh,
install-public.sh, rollback-public.sh and data-lib.sh can end with, in its
fixed words, and no last line that nothing prints. The lines are read from the
scripts' text, so that a new ending without words on the page fails here. A
value that a script fills in ($update_version, ${NAME}, $1) is any word on
the page: VERSION, RELEASE, FOLDER.
"""

import ast
import re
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
# What a script fills in: $name, ${name}, $1, $*.
FILLED_IN = re.compile(r"\$\{[^}]*\}|\$(?:[A-Za-z_][A-Za-z0-9_]*|[0-9*@])")
# A line on a page that looks like a last line.
LOOKS_LAST = re.compile(r"(?:refused|failed|done): \S")
FENCE = re.compile(r"^```[^\n]*\n(.*?)^```", re.MULTILINE | re.DOTALL)
CODE = re.compile(r"`([^`\n]+)`")
LINK = re.compile(r"\]\(([^)\s]+)\)")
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


def entries(folder: Path) -> set[str]:
    """The names in FOLDER that belong to the repository: not hidden, and not
    a folder that .gitignore keeps out (such as instance/, which a run makes)."""
    rules = (ROOT / ".gitignore").read_text().splitlines()
    ignored = {match[1] for rule in rules if (match := FOLDER_RULE.fullmatch(rule))}
    return {
        entry.name
        for entry in folder.iterdir()
        if not entry.name.startswith(".") and entry.name not in ignored
    }


def repository_paths(page: Path) -> list[tuple[str, Path]]:
    """Each path of the repository that PAGE names in backticks or links to,
    with the part of it that must exist (up to the first placeholder)."""
    top, beside = entries(ROOT), entries(page.parent)
    found = []
    for span in CODE.findall(FENCE.sub("", page.read_text())):
        if re.search(r"\s|://", span) or span[0] in "/~$-.":
            continue
        parts = span.rstrip("/").split("/")
        if parts[0] in beside:
            folder = page.parent
        elif parts[0] in top:
            folder = ROOT
        elif len(parts) == 1 and span.endswith((".sh", ".py", ".md")):
            folder = page.parent  # a file of this folder, which is not there
        else:
            continue  # a path on the server, or a name that is not a file
        known = []
        for part in parts:
            if PLACEHOLDER.search(part):
                break
            known.append(part)
        found.append((span, folder.joinpath(*known)))
    for target in LINK.findall(page.read_text()):
        if not re.match(r"[a-z]+:|#", target):
            found.append((target, page.parent / target.split("#")[0]))
    return found


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_every_path_of_the_repository_that_a_page_names_is_there(page: Path) -> None:
    assert page.is_file()
    missing = [span for span, path in repository_paths(page) if not path.exists()]
    assert missing == []


@pytest.mark.parametrize("page", PAGES, ids=lambda page: str(page.relative_to(ROOT)))
def test_no_page_names_what_the_app_no_longer_reads(page: Path) -> None:
    text = page.read_text()
    for gone in ("uc_nzgd_v0p8p2", "NZGD_DATABASE_PATH", "LAST_NZGD_RETRIEVAL"):
        assert gone not in text, gone
