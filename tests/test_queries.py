import math
import sqlite3
import warnings
from pathlib import Path

import pandas as pd
import pytest

from geotech_data_explorer import data, fields, queries

DEFAULTS = ("andrus_2007_pleistocene", "brandenberg_2010", "boore_2004")


@pytest.fixture
def conn(data_dir: Path):
    with data.open_data(data_dir) as connection:
        yield connection


def by_test(frame: pd.DataFrame, column: str):
    return frame.set_index("test_id")[column].dropna().to_dict()


def test_there_are_44_fields_and_each_is_a_column_of_the_map(conn: sqlite3.Connection):
    assert len(fields.FIELDS) == 44
    assert len(fields.TEXT_FIELDS) == 17 and len(fields.NUMBER_FIELDS) == 26
    assert fields.BOOL_FIELDS == {"vs30_available"}
    frame = queries.map_tests(conn, *DEFAULTS)
    assert {field.name for field in fields.FIELDS} <= set(frame.columns)


def test_the_methods_of_a_kind(conn: sqlite3.Connection):
    assert queries.vs30_methods(conn, "cpt to vs") == [
        "andrus_2007_pleistocene",
        "mcgann_2015",
    ]
    assert queries.vs30_methods(conn, "spt to vs") == ["brandenberg_2010", "kwak_2015"]


def test_the_map_has_every_sounding_and_every_borehole_with_a_test(
    conn: sqlite3.Connection,
):
    frame = queries.map_tests(conn, *DEFAULTS)
    assert sorted(frame["test_id"]) == [
        20000001,
        20000002,
        20000003,
        30000001,
        30000003,
    ]
    assert frame["nzgd_id"].nunique() == 4
    assert by_test(frame, "record_name") == {
        20000001: "CPT_1001",
        20000002: "CPT_1001",
        20000003: "CPT_1003",
        30000001: "BH_1002",
        30000003: "BH_1006",
    }
    assert by_test(frame, "max_depth_m")[30000001] == 4.5
    assert by_test(frame, "reading_count")[30000001] == 3


def test_direct_stands_before_the_chosen_boore_method(conn: sqlite3.Connection):
    frame = queries.map_tests(conn, *DEFAULTS)
    assert by_test(frame, "vs30") == {20000001: 200.0, 20000002: 300.0}
    assert by_test(frame, "vs30_method") == {20000001: "boore_2004", 20000002: "direct"}
    assert by_test(frame, "vs30_ln_stddev") == {20000001: 0.2, 20000002: 0.1}
    assert int(frame["vs30_available"].sum()) == 2


def test_the_boore_choice_changes_which_tests_have_an_estimate(
    conn: sqlite3.Connection,
):
    frame = queries.map_tests(
        conn, "andrus_2007_pleistocene", "brandenberg_2010", "boore_2011"
    )
    assert by_test(frame, "vs30") == {20000001: 240.0, 20000002: 300.0, 30000001: 220.0}


def test_the_correlation_choice_changes_the_values(conn: sqlite3.Connection):
    frame = queries.map_tests(conn, "mcgann_2015", "kwak_2015", "boore_2004")
    assert by_test(frame, "vs30") == {20000001: 210.0, 20000002: 310.0, 30000001: 190.0}


def test_the_residuals(conn: sqlite3.Connection):
    frame = queries.map_tests(conn, *DEFAULTS)
    assert by_test(frame, "gwl_residual") == {
        20000001: pytest.approx(0.5),
        30000001: pytest.approx(1.3),
    }
    assert by_test(frame, "vs30_log_residual") == {
        20000001: pytest.approx(math.log(200 / 250)),
        20000002: pytest.approx(math.log(300 / 250)),
    }


@pytest.mark.parametrize(
    "choice",
    [
        ("nope", "brandenberg_2010", "boore_2004"),
        ("andrus_2007_pleistocene", "nope", "boore_2004"),
        ("andrus_2007_pleistocene", "brandenberg_2010", "direct"),
        ("brandenberg_2010", "brandenberg_2010", "boore_2004"),
    ],
)
def test_an_unknown_method_is_refused(
    conn: sqlite3.Connection, choice: tuple[str, str, str]
):
    with pytest.raises(ValueError, match="Unknown option"):
        queries.map_tests(conn, *choice)


def test_a_record_without_site_context_stays(data_dir: Path):
    with sqlite3.connect(data_dir / "site_context.db") as writable:
        writable.execute("DELETE FROM record_place_name WHERE record_id = 10000001")
        writable.execute("DELETE FROM record_model_value WHERE record_id = 10000001")
    with data.open_data(data_dir) as conn:
        frame = queries.map_tests(conn, *DEFAULTS)
    row = frame.set_index("test_id").loc[20000001]
    assert len(frame) == 5 and row["vs30"] == 200.0
    assert all(
        math.isnan(row[name])
        for name in ("foster_2019_vs30", "vs30_log_residual", "gwl_residual")
    )
    assert row["region"] is None or row["region"] != row["region"]


def test_a_record(conn: sqlite3.Connection):
    found = queries.record(conn, 1001)
    assert (found["record_id"], found["record_name"], found["investigation_date"]) == (
        10000001,
        "CPT_1001",
        "2020-03-04",
    )
    assert (
        found["district"],
        found["foster_2019_vs30"],
        found["merged_into_nzgd_id"],
    ) == ("Christchurch City", 250.0, None)
    assert queries.record(conn, 1002)["record_name"] == "BH_1002"
    assert queries.record(conn, 1007)["record_name"] == "DMT_1007"
    assert queries.record(conn, 1005)["merged_into_nzgd_id"] == 1001
    assert queries.record(conn, 1003)["investigation_name"] is None
    assert queries.record(conn, 1003)["foster_2019_vs30"] is None
    assert queries.record(conn, 9999) is None


def test_the_place_names(conn: sqlite3.Connection):
    names = queries.place_names(conn)
    assert names["region"] == ["Canterbury", "North Auckland", "Wellington"]
    assert names["suburb"] == ["Central City", "Te Aro"]


def test_the_soundings_of_a_record(conn: sqlite3.Connection):
    found = queries.soundings(conn, 10000001)
    assert found["cpt_id"].tolist() == [20000001, 20000002]
    assert found.loc[
        0, ["measured_gwl_m", "measured_gwl_kind", "termination_class"]
    ].tolist() == [1.7, "measured", "target depth"]
    assert not {"source_sheet", "source_location", "termination_as_written"} & set(
        found.columns
    )
    assert queries.soundings(conn, 10000002).empty


def test_the_readings_of_a_sounding(conn: sqlite3.Connection):
    found = queries.cpt_readings(conn, 20000001)
    assert found.columns.tolist() == ["depth_m", "qc_mpa", "fs_mpa", "u2_mpa"]
    assert found["depth_m"].tolist() == [0.02, 7.5, 15.0]
    assert queries.cpt_readings(conn, 20000002)["u2_mpa"].isna().all()


def test_the_borehole_of_a_record(conn: sqlite3.Connection):
    found = queries.boreholes(conn, 10000002)
    assert found["borehole_id"].tolist() == [30000001]
    assert found.loc[
        0, ["source_file_kind", "hammer_efficiency_percent", "measured_gwl_m"]
    ].tolist() == ["AGS", 75.0, 2.5]


def test_the_spt_tests_of_a_borehole(conn: sqlite3.Connection):
    found = queries.spt_tests(conn, 30000001)
    assert found["depth_m"].tolist() == [1.5, 3.0, 4.5]
    assert found["n_value"].astype("Int64").tolist() == [12, pd.NA, 30]
    assert found.loc[
        1, ["refusal", "main_drive_blows", "main_as_written"]
    ].tolist() == [
        "in the main drive",
        50,
        "50/75mm",
    ]
    assert queries.spt_tests(conn, 30000002).empty


def test_the_soil_layers_of_a_borehole(conn: sqlite3.Connection):
    found = queries.soil_layers(conn, 30000001)
    assert found["soil_types"].tolist() == ["sand + silt", "gravel"]
    assert found["thickness_m"].tolist()[0] == 2.0
    assert pd.isna(found["thickness_m"].tolist()[1])


def test_what_the_estimates_of_a_test_took(conn: sqlite3.Connection):
    assert (
        queries.vs30_input(conn, "cpt", 20000001)["water_depth_origin"]
        == "measured or stated"
    )
    assert queries.vs30_input(conn, "borehole", 30000002) is None


def test_every_estimate_of_a_test(conn: sqlite3.Connection):
    found = queries.vs30_estimates(conn, "cpt", 20000001, 250.0)
    assert len(found) == 6
    row = found[
        (found["vs_method"] == "andrus_2007_pleistocene")
        & (found["vs30_method"] == "boore_2004")
    ].iloc[0]
    assert (row["outcome"], row["vs30_m_per_s"], row["ln_stddev"]) == (
        "estimated",
        200.0,
        0.2,
    )
    assert row["log_residual"] == pytest.approx(math.log(200 / 250))
    none = found[found["vs30_method"] == "direct"].iloc[0]
    assert (none["outcome"], none["reason"]) == (
        "not eligible",
        "the profile does not reach 30 m",
    )
    assert (
        queries.vs30_estimates(conn, "cpt", 20000001, None)["log_residual"].isna().all()
    )


def test_the_words_of_a_column(conn: sqlite3.Connection):
    assert queries.vocabulary(conn, "cpt", "termination_class") == [
        ("target depth", "The sounding reached the depth it was meant to.")
    ]


def test_the_table_of_methods(conn: sqlite3.Connection):
    table = queries.vs30_method_table(conn)
    assert [row["method"] for row in table] == [
        "andrus_2007_pleistocene",
        "mcgann_2015",
        "brandenberg_2010",
        "kwak_2015",
        "direct",
        "boore_2004",
        "boore_2011",
    ]
    assert table[3] == {
        "method": "kwak_2015",
        "kind": "spt to vs",
        "citation": "kwak_2015 citation",
        "checked_against": "the paper",
        "valid_range": "kwak_2015 range",
        "note": "kwak_2015 note",
    }


@pytest.mark.parametrize("foster", [0.0, -1.0])
def test_a_foster_value_that_is_not_above_zero_gives_no_residual_and_no_warning(
    conn: sqlite3.Connection, foster: float
):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        found = queries.vs30_estimates(conn, "cpt", 20000001, foster)
    assert found["log_residual"].isna().all()
