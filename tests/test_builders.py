import sqlite3
from pathlib import Path

import pytest
from builders import BUILD_ID, NEVER_SHOWN, make_data_dir

COUNTS = {
    "curated.db": {
        "record": 7,
        "cpt": 3,
        "cpt_reading": 8,
        "cpt_trace_source": 1,
        "borehole": 3,
        "spt_test": 5,
        "soil_layer": 3,
        "soil_layer_type": 4,
        "velocity_profile": 1,
        "velocity_reading": 2,
        "dilatometer": 1,
        "dilatometer_reading": 2,
        "finding": 1,
        "value_source": 1,
        "curation_run": 1,
        "build_info": 1,
        "vocabulary": 3,
    },
    "site_context.db": {
        "record_place_name": 7,
        "model": 5,
        "record_model_value": 25,
        "record_model_values": 5,
    },
    "vs30_estimates.db": {
        "vs30_run": 1,
        "vs30_method": 7,
        "vs30_input": 5,
        "vs30_estimate": 30,
    },
}


@pytest.mark.parametrize("name", COUNTS)
def test_each_database_is_sound_and_holds_the_made_up_records(
    tmp_path: Path, name: str
) -> None:
    folder = make_data_dir(tmp_path / "data")
    with sqlite3.connect(folder / name) as conn:
        assert conn.execute("PRAGMA quick_check").fetchall() == [("ok",)]
        assert conn.execute("PRAGMA foreign_key_check").fetchall() == []
        assert conn.execute("SELECT build_id FROM build_info").fetchall() == [
            (BUILD_ID,)
        ]
        for table, rows in COUNTS[name].items():
            count = conn.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            assert count == rows, table


# The columns whose text the app never shows, on a page or in a download. The
# made-up data holds a marker of NEVER_SHOWN in each, so that the test in
# test_hidden_text.py can look for it everywhere.
NEVER_SHOWN_COLUMNS = {
    ("cpt", "source_sheet"),
    ("cpt", "source_location"),
    ("cpt", "termination_as_written"),
    ("cpt_trace_source", "depth_header_as_written"),
    ("cpt_trace_source", "qc_header_as_written"),
    ("cpt_trace_source", "fs_header_as_written"),
    ("cpt_trace_source", "u2_header_as_written"),
    ("cpt_trace_source", "reader_marks"),
    ("finding", "source_file"),
    ("finding", "source_sheet"),
    ("finding", "label_as_written"),
    ("finding", "value_as_written"),
    ("finding", "note"),
    ("velocity_profile", "source_sheet"),
    ("velocity_profile", "source_column"),
    ("velocity_profile", "source_location"),
    ("velocity_profile", "test_comment"),
    ("dilatometer", "source_sheet"),
    ("dilatometer", "test_name"),
    ("dilatometer", "push"),
    ("dilatometer", "test_comment"),
    ("dilatometer", "reader_marks"),
}
# The names of columns that the rules of the app name as never shown.
NEVER_SHOWN_NAMES = {
    "source_sheet",
    "source_location",
    "source_column",
    "termination_as_written",
    "test_comment",
    "reader_marks",
}


def test_every_column_of_those_names_in_the_schemas_is_listed(tmp_path: Path) -> None:
    folder = make_data_dir(tmp_path / "data")
    named = set()
    for name in COUNTS:
        with sqlite3.connect(folder / name) as conn:
            tables = [
                row[0]
                for row in conn.execute(
                    "SELECT name FROM sqlite_master WHERE type IN ('table', 'view')"
                )
            ]
            for table in tables:
                for column in conn.execute(f"PRAGMA table_info({table})"):
                    if column[1] in NEVER_SHOWN_NAMES:
                        named.add((table, column[1]))
        conn.close()
    assert named <= NEVER_SHOWN_COLUMNS


@pytest.mark.parametrize(("table", "column"), sorted(NEVER_SHOWN_COLUMNS))
def test_every_column_never_shown_holds_a_marker(
    tmp_path: Path, table: str, column: str
) -> None:
    folder = make_data_dir(tmp_path / "data")
    with sqlite3.connect(folder / "curated.db") as conn:
        values = [row[0] for row in conn.execute(f"SELECT {column} FROM {table}")]
    conn.close()
    held = [value for value in values if value is not None]
    assert held, "the column holds no text"
    assert all(any(marker in value for marker in NEVER_SHOWN) for value in held)


def test_a_stamp_can_be_changed(tmp_path: Path) -> None:
    folder = make_data_dir(tmp_path / "data", vs30_shape_version=9)
    with sqlite3.connect(folder / "vs30_estimates.db") as conn:
        assert conn.execute("SELECT schema_version FROM build_info").fetchone() == (9,)
