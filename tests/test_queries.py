import math
import sqlite3
import warnings
from pathlib import Path

import pandas as pd
import pytest
from builders import give_cautions_of_improved_ground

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


@pytest.fixture
def others(conn: sqlite3.Connection) -> pd.DataFrame:
    return queries.other_tests(conn)


def test_the_other_tests_have_the_columns_and_types_of_the_map(
    conn: sqlite3.Connection, others: pd.DataFrame
):
    tests = queries.map_tests(conn, *DEFAULTS)
    assert list(others.columns) == list(tests.columns)
    assert others.dtypes.to_dict() == tests.dtypes.to_dict()


def test_the_other_tests_search_the_model_values_of_their_own_records(
    conn: sqlite3.Connection,
):
    # The view record_model_values adds up the values of every record. The
    # other tests are few: their query looks up the values of their records.
    statements = []
    conn.set_trace_callback(statements.append)
    try:
        queries.other_tests(conn)
    finally:
        conn.set_trace_callback(None)
    plan = [
        step
        for sql in statements
        for *_, step in conn.execute("EXPLAIN QUERY PLAN " + sql)
    ]
    looked_up = [step for step in plan if "record_model_value" in step]
    assert looked_up
    assert [step for step in looked_up if step.startswith("SCAN")] == []


def test_the_other_tests_have_the_model_values_of_their_records(
    conn: sqlite3.Connection, others: pd.DataFrame
):
    models = [
        "foster_2019_vs30",
        "foster_2019_vs30_stddev",
        "westerhoff_2018_gwl",
        "nlm_2025_gwl",
        "nlm_2025_gwl_stddev",
    ]
    tests = queries.map_tests(conn, *DEFAULTS).set_index("test_id")
    found = others.set_index("test_id")
    # Record 1001 holds the sounding 20000001 and the profile 40000001.
    assert found.loc[40000001, models].tolist() == tests.loc[20000001, models].tolist()
    assert found.loc[40000001, models].notna().all()
    # Record 1007 has no value of any model.
    assert found.loc[50000001, models].isna().all()


def test_every_velocity_profile_and_dilatometer_test_is_given(others: pd.DataFrame):
    assert list(others["test_id"]) == [40000001, 40000002, 40000003, 50000001, 50000002]
    assert list(others["type_prefix"]) == ["VS", "VS", "VP", "DMT", "DMT"]
    assert list(others["test_kind"]) == ["velocity_profile"] * 3 + ["dilatometer"] * 2
    assert list(others["record_name"]) == ["CPT_1001"] + ["DMT_1007"] * 4
    assert list(others["min_depth_m"]) == [0.0, 1.0, 1.0, 1.0, 1.5]
    assert list(others["max_depth_m"]) == [15.0, 3.0, 2.0, 2.0, 1.5]
    assert list(others["reading_count"]) == [3, 3, 2, 2, 1]
    assert not others["vs30_available"].any() and others["vs30"].isna().all()
    assert others["cpt_id"].isna().all() and others["borehole_id"].isna().all()
    assert others["measured_gwl_m"].tolist()[3] == 1.2
    assert list(others["region"])[1] == "Wellington"


def test_the_record_names_follow_the_rule_of_the_other_tests(
    conn: sqlite3.Connection,
):
    assert queries.record(conn, 1001)["record_name"] == "CPT_1001"
    assert queries.record(conn, 1007)["record_name"] == "DMT_1007"


def test_the_velocity_profiles_of_a_record(conn: sqlite3.Connection):
    found = queries.velocity_profiles(conn, 10000007)
    assert found.columns.tolist() == [
        "velocity_profile_id",
        "wave_type",
        "depth_kind",
        "sounding_match",
        "improvement",
        "source_file",
        "reading_count",
        "min_depth_m",
        "max_depth_m",
    ]
    assert found.values.tolist() == [
        [40000002, "S", "point", "only", None, "DMT_1007.xlsx", 3, 1.0, 3.0],
        [40000003, "P", "point", "unmatched", None, "DMT_1007 <b>.xlsx", 2, 1.0, 2.0],
    ]
    first = queries.velocity_profiles(conn, 10000001)
    assert first.loc[0, ["min_depth_m", "max_depth_m"]].tolist() == [0.0, 15.0]
    empty = queries.velocity_profiles(conn, 10000002)
    assert empty.empty and empty.columns.tolist() == found.columns.tolist()


def test_the_readings_of_a_velocity_profile(conn: sqlite3.Connection):
    columns = [
        "top_depth_m",
        "bottom_depth_m",
        "depth_m",
        "velocity_m_per_s",
        "lower_bound_m_per_s",
        "upper_bound_m_per_s",
    ]
    interval = queries.velocity_readings(conn, 40000001)
    assert interval.columns.tolist() == columns
    assert set(interval.dtypes.astype(str)) == {"float64"}
    assert interval.fillna(-1).values.tolist() == [
        [0.0, 5.0, -1, 150.0, -1, -1],
        [5.0, 10.0, -1, 200.0, -1, -1],
        [12.0, 15.0, -1, 260.0, -1, -1],
    ]
    point = queries.velocity_readings(conn, 40000002)
    assert point.fillna(-1).values.tolist() == [
        [-1, -1, 1.0, 120.0, 110.0, 135.0],
        [-1, -1, 2.0, 140.0, -1, -1],
        [-1, -1, 3.0, 160.0, 150.0, 175.0],
    ]
    assert math.isnan(point.loc[1, "lower_bound_m_per_s"])
    assert queries.velocity_readings(conn, 40000099).empty


def test_the_dilatometer_tests_of_a_record(conn: sqlite3.Connection):
    found = queries.dilatometers(conn, 10000007)
    assert found.columns.tolist() == [
        "dilatometer_id",
        "sounding_match",
        "improvement",
        "source_file",
        "reading_count",
        "min_depth_m",
        "max_depth_m",
        "membrane_calibration_a_kpa",
        "membrane_calibration_b_kpa",
        "measured_gwl_m",
        "measured_gwl_kind",
        "assumed_gwl_m",
        "assumed_gwl_kind",
        "collapse_depth_m",
        "predrill_depth_m",
    ]
    assert found["dilatometer_id"].tolist() == [50000001, 50000002]
    first = found.iloc[0]
    assert first[["sounding_match", "source_file", "reading_count"]].tolist() == [
        "only",
        "DMT_1007.xlsx",
        2,
    ]
    assert first[
        [
            "min_depth_m",
            "max_depth_m",
            "membrane_calibration_a_kpa",
            "membrane_calibration_b_kpa",
            "measured_gwl_m",
            "measured_gwl_kind",
            "predrill_depth_m",
        ]
    ].tolist() == [1.0, 2.0, 15.0, 40.0, 1.2, "measured", 0.5]
    second = found.iloc[1]
    assert second["sounding_match"] == "unmatched"
    assert second["min_depth_m"] == 1.5 and second["max_depth_m"] == 1.5
    for name in (
        "membrane_calibration_a_kpa",
        "membrane_calibration_b_kpa",
        "measured_gwl_m",
        "assumed_gwl_m",
        "collapse_depth_m",
        "predrill_depth_m",
    ):
        assert math.isnan(second[name])
    assert pd.isna(second["measured_gwl_kind"]) and pd.isna(second["assumed_gwl_kind"])
    empty = queries.dilatometers(conn, 10000002)
    assert empty.empty and empty.columns.tolist() == found.columns.tolist()


def test_the_readings_of_a_dilatometer_test(conn: sqlite3.Connection):
    found = queries.dilatometer_readings(conn, 50000001)
    assert found.columns.tolist() == [
        "depth_m",
        "a_kpa",
        "b_kpa",
        "c_kpa",
        "p0_kpa",
        "p1_kpa",
        "p2_kpa",
    ]
    assert set(found.dtypes.astype(str)) == {"float64"}
    assert found.fillna(-1).values.tolist() == [
        [1.0, 100.0, 200.0, -1, 105.0, 190.0, -1],
        [2.0, 120.0, 240.0, -1, 126.0, -1, -1],
    ]
    second = queries.dilatometer_readings(conn, 50000002)
    assert second.fillna(-1).values.tolist() == [[1.5, -1, -1, -1, 80.0, 150.0, -1]]
    assert queries.dilatometer_readings(conn, 50000099).empty


def test_with_no_such_tests_the_other_tests_are_an_empty_frame(data_dir: Path):
    with data.open_data(data_dir) as conn:
        tests = queries.map_tests(conn, *DEFAULTS)
    with sqlite3.connect(data_dir / "curated.db") as writable:
        for table in (
            "velocity_reading",
            "velocity_profile",
            "dilatometer_reading",
            "dilatometer",
        ):
            writable.execute(f"DELETE FROM {table}")
    with data.open_data(data_dir) as conn:
        empty = queries.other_tests(conn)
    assert empty.empty
    assert list(empty.columns) == list(tests.columns)
    assert empty.dtypes.to_dict() == tests.dtypes.to_dict()


def _empty_the_readings(data_dir: Path, table: str, column: str, test_id: int) -> None:
    with sqlite3.connect(data_dir / "curated.db") as writable:
        writable.execute(f"DELETE FROM {table} WHERE {column} = ?", (test_id,))


@pytest.mark.parametrize(
    "table, column, test_id",
    [
        ("velocity_reading", "velocity_profile_id", 40000003),
        ("dilatometer_reading", "dilatometer_id", 50000002),
    ],
)
def test_a_test_with_no_readings_still_has_a_row(
    data_dir: Path, table: str, column: str, test_id: int
):
    with data.open_data(data_dir) as conn:
        tests = queries.map_tests(conn, *DEFAULTS)
    _empty_the_readings(data_dir, table, column, test_id)
    with data.open_data(data_dir) as conn:
        others = queries.other_tests(conn)
        profiles = queries.velocity_profiles(conn, 10000007)
        dilatometers = queries.dilatometers(conn, 10000007)
    assert len(others) == 5
    row = others.set_index("test_id").loc[test_id]
    assert row["reading_count"] == 0
    assert math.isnan(row["min_depth_m"]) and math.isnan(row["max_depth_m"])
    assert others.dtypes.to_dict() == tests.dtypes.to_dict()
    page = profiles if test_id == 40000003 else dilatometers
    page_row = page.set_index(page.columns[0]).loc[test_id]
    assert page_row["reading_count"] == 0 and math.isnan(page_row["min_depth_m"])


def test_a_velocity_profile_of_a_record_with_a_borehole_is_named_by_the_borehole(
    data_dir: Path,
):
    with sqlite3.connect(data_dir / "curated.db") as writable:
        writable.execute(
            "UPDATE velocity_profile SET record_id = 10000002 "
            "WHERE velocity_profile_id = 40000001"
        )
    with data.open_data(data_dir) as conn:
        others = queries.other_tests(conn)
        expected = queries.record(conn, 1002)["record_name"]
    assert expected == "BH_1002"
    assert others.set_index("test_id").loc[40000001, "record_name"] == "BH_1002"


def _cautions(conn: sqlite3.Connection) -> dict[int, str]:
    found = queries.other_test_cautions(conn)
    assert found.columns.tolist() == ["test_kind", "test_id", "caution"]
    return dict(zip(found["test_id"], found["caution"], strict=True))


def _words(frame: pd.DataFrame) -> list[str | None]:
    """Give the words of improved ground of a frame, None where there is none."""
    return [None if pd.isna(word) else word for word in frame["improvement"]]


IMPROVED = "may be of improved ground"
ANOTHER = "may belong to another investigation"


def test_the_made_up_tests_have_no_caution_of_improved_ground(
    conn: sqlite3.Connection, others: pd.DataFrame
):
    # Their records are listed as soundings (SCP, DMT), and their comments are
    # a marker word or nothing.
    for frame in (
        queries.velocity_profiles(conn, 10000001),
        queries.velocity_profiles(conn, 10000007),
        queries.dilatometers(conn, 10000007),
    ):
        assert frame["improvement"].isna().all()
    assert _cautions(conn) == {
        40000001: "",
        40000002: "",
        40000003: ANOTHER,
        50000001: "",
        50000002: ANOTHER,
    }
    found = queries.other_test_cautions(conn)
    assert found[["test_kind", "test_id"]].values.tolist() == (
        others[["test_kind", "test_id"]].values.tolist()
    )


def test_the_words_of_improved_ground(data_dir: Path):
    give_cautions_of_improved_ground(data_dir)
    with data.open_data(data_dir) as conn:
        on_1002 = queries.velocity_profiles(conn, 10000002)
        on_1006 = queries.velocity_profiles(conn, 10000006)
        on_1007 = queries.velocity_profiles(conn, 10000007)
        dilatometers = queries.dilatometers(conn, 10000007)
        cautions = _cautions(conn)
    # 1002 is listed as a borehole (RC), 1006 as neither a sounding nor a
    # borehole (SNC).
    assert on_1002["velocity_profile_id"].tolist() == [40000001]
    assert _words(on_1002) == ["crosshole"]
    assert on_1006["velocity_profile_id"].tolist() == [40000003]
    assert _words(on_1006) == ["crosshole"]
    assert _words(on_1007) == ["comment"]
    assert _words(dilatometers) == ["comment", None]
    assert cautions == {
        40000001: IMPROVED,
        40000002: IMPROVED,
        40000003: f"{IMPROVED}; {ANOTHER}",
        50000001: IMPROVED,
        50000002: ANOTHER,
    }


@pytest.mark.parametrize(
    ("comment", "word"),
    [
        ("HIDDENVSCOMMENT beside improved ground", "comment"),
        ("Trial of ground IMPROVEMENT", "comment"),
        ("unimproved ground", None),
        ("UNIMPROVED ground", None),
        ("unimproved ground beside improved ground", "comment"),
        ("natural ground", None),
        (None, None),
    ],
)
def test_a_comment_that_speaks_of_improvement(
    data_dir: Path, comment: str | None, word: str | None
):
    with sqlite3.connect(data_dir / "curated.db") as writable:
        writable.execute(
            "UPDATE velocity_profile SET test_comment = ? "
            "WHERE velocity_profile_id = 40000001",
            (comment,),
        )
        writable.execute(
            "UPDATE dilatometer SET test_comment = ? WHERE dilatometer_id = 50000001",
            (comment,),
        )
    with data.open_data(data_dir) as conn:
        profile = queries.velocity_profiles(conn, 10000001)
        dilatometers = queries.dilatometers(conn, 10000007)
    assert _words(profile) == [word]
    assert _words(dilatometers)[0] == word


@pytest.mark.parametrize(
    ("source_type", "word"),
    [
        ("RC", "crosshole"),
        ("SNC", "crosshole"),
        ("CPT", None),
        ("SCP", None),
        ("DMT", None),
    ],
)
def test_a_velocity_profile_on_a_record_that_is_not_a_sounding_is_a_crosshole_test(
    data_dir: Path, source_type: str, word: str | None
):
    # The record of profile 40000001 and of dilatometer test 50000002.
    with sqlite3.connect(data_dir / "curated.db") as writable:
        writable.execute(
            "UPDATE record SET source_type = ? WHERE record_id = 10000001",
            (source_type,),
        )
        writable.execute(
            "UPDATE dilatometer SET record_id = 10000001 WHERE dilatometer_id = 50000002"
        )
    with data.open_data(data_dir) as conn:
        profile = queries.velocity_profiles(conn, 10000001)
        dilatometer = queries.dilatometers(conn, 10000001)
    assert _words(profile) == [word]
    # A dilatometer test is never a crosshole test.
    assert _words(dilatometer) == [None]


@pytest.mark.parametrize(
    ("improvement", "sounding_match", "caution"),
    [
        (None, "matched", ""),
        (None, "only", ""),
        ("crosshole", "matched", IMPROVED),
        ("comment", "only", IMPROVED),
        (None, "unmatched", ANOTHER),
        ("comment", "unmatched", f"{IMPROVED}; {ANOTHER}"),
    ],
)
def test_the_caution_of_a_test(
    improvement: str | None, sounding_match: str, caution: str
):
    assert queries.caution(improvement, sounding_match) == caution


def test_the_merged_records(conn: sqlite3.Connection):
    # Record 1005 is merged into 1001.
    assert queries.merged_records(conn) == {10000005}
