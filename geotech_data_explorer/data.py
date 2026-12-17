"""Check the three databases made by geotech_extract, and open them for reading."""

import contextlib
import sqlite3
from collections.abc import Iterator
from dataclasses import dataclass
from pathlib import Path

import flask

# For each file: the role it must declare and the schema version this app reads.
EXPECTED: dict[str, tuple[str, int]] = {
    "curated.db": ("curated", 3),
    "site_context.db": ("site context", 3),
    "vs30_estimates.db": ("vs30 estimates", 2),
}


class DataError(RuntimeError):
    """The folder of databases cannot be read by this app."""


@dataclass(frozen=True)
class BuildInfo:
    """The stamp of the build that made the databases."""

    build_id: str
    built_at: str
    package_version: str
    git_commit: str


def _read_only_uri(path: Path) -> str:
    """Return the SQLite URI that opens ``path`` without permission to write."""
    return f"{path.resolve().as_uri()}?mode=ro"


def _check_readable(folder: Path, path: Path) -> None:
    """Raise ``DataError`` unless the file at ``path`` is there and can be read.

    The refusal says which is the case: the file is missing, or this account
    cannot read it (it cannot enter the folder, or it cannot open the file).
    Any other error of the system is raised as it is.
    """
    try:
        path.stat()
    except (FileNotFoundError, NotADirectoryError) as error:
        raise DataError(f"{path} is missing") from error
    except PermissionError as error:
        # Looking at a file needs no permission on the file itself, only on
        # the folders it is in: the account cannot enter one of them.
        raise DataError(f"{folder} cannot be read by this account") from error
    try:
        path.open("rb").close()
    except PermissionError as error:
        raise DataError(f"{path} cannot be read by this account") from error
    except IsADirectoryError:
        return  # A folder in the place of the file: it is no database.


def _query(path: Path, sql: str) -> list[tuple]:
    """Give the rows of ``sql`` run on the database at ``path``.

    Raises ``DataError`` if ``path`` cannot be read as such a database.
    """
    try:
        conn = sqlite3.connect(_read_only_uri(path), uri=True)
        try:
            return conn.execute(sql).fetchall()
        finally:
            conn.close()
    except (sqlite3.DatabaseError, OSError) as error:
        raise DataError(f"{path} is not a database made by geotech_extract") from error


def _read_build_info(path: Path) -> tuple[str, str, int, str, str, str]:
    """Read the one row of ``build_info`` of the database at ``path``."""
    rows = _query(
        path,
        "SELECT build_id, role, schema_version, package_version, "
        "git_commit, built_at FROM build_info",
    )
    if len(rows) != 1:
        raise DataError(f"{path} is not a database made by geotech_extract")
    return rows[0]


def _scalar(path: Path, sql: str) -> object:
    """Return the first value of the first row of ``sql`` run on ``path``.

    Raises ``DataError``, naming ``path``, if the query cannot be run.
    """
    rows = _query(path, sql)
    return rows[0][0] if rows else None


def check_data_dir(folder: str | Path) -> BuildInfo:
    """Raise ``DataError`` unless ``folder`` holds three databases this app reads.

    Returns the build stamp of ``curated.db``.
    """
    folder = Path(folder)
    stamps = {}
    for name, (role, version) in EXPECTED.items():
        path = folder / name
        _check_readable(folder, path)
        build_id, found_role, found_version, package_version, git_commit, built_at = (
            _read_build_info(path)
        )
        if found_role != role:
            raise DataError(f"{path} is the '{found_role}' database; expected '{role}'")
        if found_version != version:
            raise DataError(
                f"{path} has schema version {found_version}; "
                f"this app reads version {version}"
            )
        stamps[name] = BuildInfo(build_id, built_at, package_version, git_commit)

    curated = folder / "curated.db"
    vs30 = folder / "vs30_estimates.db"
    vs30_curated_build_id = _scalar(vs30, "SELECT curated_build_id FROM vs30_run")
    vs30_curation_started_at = _scalar(vs30, "SELECT curation_started_at FROM vs30_run")
    latest_started_at = _scalar(
        curated, "SELECT started_at FROM curation_run ORDER BY run_id DESC LIMIT 1"
    )
    # geotech_extract records every curation it makes of curated.db.
    if latest_started_at is None:
        raise DataError(f"{curated} is not a database made by geotech_extract")

    build_ids = {stamp.build_id for stamp in stamps.values()}
    if len(build_ids) != 1 or vs30_curated_build_id not in build_ids:
        raise DataError(f"the three databases in {folder} are not of one build")
    if vs30_curation_started_at != latest_started_at:
        raise DataError(
            f"vs30_estimates.db in {folder} was made from an earlier curation "
            "of curated.db"
        )
    return stamps["curated.db"]


@contextlib.contextmanager
def open_data(folder: str | Path | None = None) -> Iterator[sqlite3.Connection]:
    """Open the three databases read-only on one connection, closed on leaving.

    ``curated.db`` is the main database; the others are attached as ``context``
    and ``vs30``. ``folder`` defaults to the app's configured ``DATA_DIR``.
    """
    if folder is None:
        folder = flask.current_app.config["DATA_DIR"]
    folder = Path(folder)
    conn = sqlite3.connect(_read_only_uri(folder / "curated.db"), uri=True)
    try:
        conn.execute(
            "ATTACH DATABASE ? AS context",
            (_read_only_uri(folder / "site_context.db"),),
        )
        conn.execute(
            "ATTACH DATABASE ? AS vs30",
            (_read_only_uri(folder / "vs30_estimates.db"),),
        )
        yield conn
    finally:
        conn.close()
