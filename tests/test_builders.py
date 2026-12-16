import sqlite3
from pathlib import Path

import pytest
from builders import BUILD_ID, make_data_dir

COUNTS = {
    "curated.db": {
        "record": 7,
        "cpt": 3,
        "cpt_reading": 8,
        "borehole": 3,
        "spt_test": 5,
        "soil_layer": 3,
        "soil_layer_type": 4,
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


def test_a_stamp_can_be_changed(tmp_path: Path) -> None:
    folder = make_data_dir(tmp_path / "data", vs30_shape_version=9)
    with sqlite3.connect(folder / "vs30_estimates.db") as conn:
        assert conn.execute("SELECT schema_version FROM build_info").fetchone() == (9,)
