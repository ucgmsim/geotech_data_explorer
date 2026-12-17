import os
import sqlite3
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

import pytest
from builders import BUILD_ID, BUILT_AT, PACKAGE_VERSION, make_data_dir

from geotech_data_explorer import create_app, data

# The root account reads whatever the permissions say.
needs_permissions = pytest.mark.skipif(
    os.geteuid() == 0, reason="permissions do not bind the root account"
)


@contextmanager
def permissions(path: Path, mode: int) -> Iterator[None]:
    """Give ``path`` the permissions ``mode``, and put them back on leaving."""
    before = stat.S_IMODE(path.stat().st_mode)
    path.chmod(mode)
    try:
        yield
    finally:
        path.chmod(before)


def refusal(folder: Path) -> str:
    with pytest.raises(data.DataError) as refused:
        data.check_data_dir(folder)
    return str(refused.value)


def change(path: Path, sql: str) -> None:
    with sqlite3.connect(path) as conn:
        conn.execute(sql)
    conn.close()


def test_the_made_up_data_is_accepted(data_dir: Path) -> None:
    info = data.check_data_dir(data_dir)
    assert (info.build_id, info.built_at, info.package_version) == (
        BUILD_ID,
        BUILT_AT,
        PACKAGE_VERSION,
    )


@pytest.mark.parametrize(
    ("change", "message"),
    [
        (
            {"curated_role": "as extracted"},
            r"curated\.db is the 'as extracted' database; expected 'curated'",
        ),
        (
            {"curated_schema_version": 4},
            r"curated\.db has schema version 4; this app reads version 3",
        ),
        (
            {"vs30_shape_version": 3},
            r"vs30_estimates\.db has schema version 3; this app reads version 2",
        ),
        (
            {"context_build_id": "2025-01-01T00:00:00Z-0000000"},
            "are not of one build",
        ),
        (
            {"vs30_curated_build_id": "2025-01-01T00:00:00Z-0000000"},
            "are not of one build",
        ),
        (
            {"vs30_curation_started_at": "2025-01-01T00:00:00Z"},
            "was made from an earlier curation",
        ),
    ],
)
def test_data_of_another_kind_is_refused(
    tmp_path: Path, change: dict, message: str
) -> None:
    folder = make_data_dir(tmp_path / "data", **change)
    with pytest.raises(data.DataError, match=message):
        data.check_data_dir(folder)


def test_a_missing_file_is_refused(data_dir: Path) -> None:
    (data_dir / "site_context.db").unlink()
    with pytest.raises(data.DataError, match=r"site_context\.db is missing"):
        data.check_data_dir(data_dir)


def test_a_missing_folder_is_refused(tmp_path: Path) -> None:
    with pytest.raises(data.DataError, match="is missing"):
        data.check_data_dir(tmp_path / "nowhere")


@pytest.mark.parametrize("content", [b"not a database", b""])
def test_a_file_that_is_no_database_is_refused(data_dir: Path, content: bytes) -> None:
    (data_dir / "vs30_estimates.db").write_bytes(content)
    with pytest.raises(
        data.DataError,
        match=r"vs30_estimates\.db is not a database made by geotech_extract",
    ):
        data.check_data_dir(data_dir)


def test_a_folder_in_place_of_a_file_is_refused(data_dir: Path) -> None:
    (data_dir / "curated.db").unlink()
    (data_dir / "curated.db").mkdir()
    with pytest.raises(
        data.DataError,
        match=r"curated\.db is not a database made by geotech_extract",
    ):
        data.check_data_dir(data_dir)


@needs_permissions
def test_a_folder_that_cannot_be_entered_is_refused(data_dir: Path) -> None:
    with permissions(data_dir, stat.S_IRUSR | stat.S_IWUSR):
        said = refusal(data_dir)
    assert said == f"{data_dir} cannot be read by this account"


@needs_permissions
@pytest.mark.parametrize("name", ["curated.db", "site_context.db", "vs30_estimates.db"])
def test_a_file_that_cannot_be_read_is_refused(data_dir: Path, name: str) -> None:
    with permissions(data_dir / name, stat.S_IWUSR):
        said = refusal(data_dir)
    assert said == f"{data_dir / name} cannot be read by this account"


@needs_permissions
def test_the_app_does_not_start_on_a_folder_it_cannot_read(
    data_dir: Path, tmp_path: Path
) -> None:
    with (
        permissions(data_dir, stat.S_IRUSR | stat.S_IWUSR),
        pytest.raises(data.DataError, match="cannot be read by this account"),
    ):
        create_app(
            {"SECRET_KEY": "x", "DATA_DIR": str(data_dir)},
            instance_path=str(tmp_path / "instance"),
        )


@pytest.mark.parametrize("sql", ["DROP TABLE curation_run", "DELETE FROM curation_run"])
def test_a_missing_curation_run_is_blamed_on_curated_db(
    data_dir: Path, sql: str
) -> None:
    change(data_dir / "curated.db", sql)
    assert refusal(data_dir) == (
        f"{data_dir / 'curated.db'} is not a database made by geotech_extract"
    )


def test_a_missing_vs30_run_is_blamed_on_vs30_estimates_db(data_dir: Path) -> None:
    change(data_dir / "vs30_estimates.db", "DROP TABLE vs30_run")
    assert refusal(data_dir) == (
        f"{data_dir / 'vs30_estimates.db'} is not a database made by geotech_extract"
    )


@pytest.mark.parametrize(
    ("name", "sql"),
    [
        ("curated.db", "DELETE FROM build_info"),
        (
            "site_context.db",
            (
                "INSERT INTO build_info SELECT 'another build', role, schema_version, "
                "package_version, git_commit, built_at, catalog, settings "
                "FROM build_info"
            ),
        ),
    ],
    ids=["no row", "two rows"],
)
def test_a_build_info_without_exactly_one_row_is_refused(
    data_dir: Path, name: str, sql: str
) -> None:
    change(data_dir / name, sql)
    assert refusal(data_dir) == (
        f"{data_dir / name} is not a database made by geotech_extract"
    )


@pytest.mark.parametrize(
    ("name", "role", "expected"),
    [
        ("site_context.db", "curated", "site context"),
        ("vs30_estimates.db", "combined with vs30 estimates", "vs30 estimates"),
    ],
)
def test_a_wrong_role_of_the_other_files_is_refused(
    data_dir: Path, name: str, role: str, expected: str
) -> None:
    change(data_dir / name, f"UPDATE build_info SET role = '{role}'")
    assert refusal(data_dir) == (
        f"{data_dir / name} is the '{role}' database; expected '{expected}'"
    )


@pytest.mark.parametrize("table", ["context.record_place_name", "vs30.vs30_estimate"])
def test_an_attached_database_is_not_written_either(data_dir: Path, table: str) -> None:
    with data.open_data(data_dir) as conn:
        before = conn.execute(f"SELECT count(*) FROM {table}").fetchone()
        with pytest.raises(sqlite3.OperationalError, match="readonly"):
            conn.execute(f"DELETE FROM {table}")
        assert conn.execute(f"SELECT count(*) FROM {table}").fetchone() == before


def test_the_connection_reads_all_three_and_writes_none(data_dir: Path) -> None:
    with data.open_data(data_dir) as conn:
        assert conn.execute("SELECT count(*) FROM cpt").fetchone() == (3,)
        assert conn.execute(
            "SELECT count(*) FROM context.record_place_name"
        ).fetchone() == (7,)
        assert conn.execute("SELECT count(*) FROM vs30.vs30_estimate").fetchone() == (
            30,
        )
        with pytest.raises(sqlite3.OperationalError):
            conn.execute("DELETE FROM cpt")


# The two tests below are carried over from the tests of the old database reader.


def test_the_connection_is_closed_on_leaving(data_dir: Path) -> None:
    with data.open_data(data_dir) as conn:
        pass
    with pytest.raises(sqlite3.ProgrammingError, match="closed"):
        conn.execute("SELECT 1")


def test_a_missing_database_is_not_created(tmp_path: Path) -> None:
    with pytest.raises(sqlite3.OperationalError), data.open_data(tmp_path):
        pass
    assert not (tmp_path / "curated.db").exists()
