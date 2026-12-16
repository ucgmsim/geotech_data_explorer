import sqlite3
from pathlib import Path

import pytest
from builders import BUILD_ID, BUILT_AT, PACKAGE_VERSION, make_data_dir

from geotech_data_explorer import data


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
