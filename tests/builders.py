"""Make a folder of three made-up databases of the shape geotech_extract makes.

The tables come from the schema files in tests/fixtures (see the README there),
so a value that the real databases could not hold is refused here as well. The
records are the ones of the test plan: every test of the app relies on them.
"""

import sqlite3
from pathlib import Path

FIXTURES = Path(__file__).parent / "fixtures"

BUILD_ID = "2026-01-02T03:04:05Z-abc1234"
BUILT_AT = "2026-01-02T03:04:05Z"
PACKAGE_VERSION = "1.0.0"
GIT_COMMIT = "v1.0.0"
CURATION_STARTED_AT = "2026-01-02T03:10:00Z"

# Text that the app must never show, on a page or in a download. The made-up
# data holds one of these in every column of that kind (see test_builders.py).
NEVER_SHOWN = (
    "Example Street",
    "HIDDENCPTSHEET",
    "HIDDENCPTLOCATION",
    "HIDDENTERMINATION",
    "HIDDENDEPTHHEADER",
    "HIDDENQCHEADER",
    "HIDDENFSHEADER",
    "HIDDENU2HEADER",
    "HIDDENCPTMARKS",
    "HIDDENFINDINGFILE",
    "HIDDENFINDINGSHEET",
    "HIDDENLABEL",
    "HIDDENVALUE",
    "HIDDENNOTE",
    "HIDDENVSSHEET",
    "HIDDENVSCOLUMN",
    "HIDDENVSLOCATION",
    "HIDDENVSCOMMENT",
    "HIDDENDMTSHEET",
    "HIDDENDMTNAME",
    "HIDDENDMTPUSH",
    "HIDDENDMTCOMMENT",
    "HIDDENDMTMARKS",
)

# ---------------------------------------------------------------- curated.db

# record_id, source_record_id, source_type, name, date, latitude, longitude, merged into
RECORDS = [
    (10000001, "1001", "SCP", "Investigation 1001", "2020-03-04", -43.50, 172.60, None),
    (10000002, "1002", "RC", "Investigation 1002", "2019-07-08", -43.51, 172.61, None),
    (10000003, "1003", "SCP", None, None, -36.85, 174.76, None),
    (10000004, "1004", "RC", "Investigation 1004", "2018-01-02", -43.52, 172.62, None),
    (10000005, "1005", "SCP", "Investigation 1005", "2020-03-04", -43.50, 172.60, 10000001),
    (10000006, "1006", "SNC", "Investigation 1006", "2021-05-06", -41.29, 174.78, None),
    (10000007, "1007", "DMT", "Investigation 1007", "2022-02-02", -41.30, 174.79, None),
]  # fmt: skip

# Columns of a sounding that differ from one to the next; the others are NULL.
CPTS = [
    {
        "cpt_id": 20000001,
        "record_id": 10000001,
        "source_file": "CPT_1001_a.xlsx",
        "source_sheet": "12 Example Street",
        "min_depth_m": 0.02,
        "max_depth_m": 15.0,
        "measured_gwl_m": 1.7,
        "measured_gwl_kind": "measured",
        "predrill_depth_m": 0.0,
        "cone_area_ratio": 0.8,
        "termination_class": "target depth",
        "termination_as_written": "Stopped at 12 Example Street",
    },
    {
        "cpt_id": 20000002,
        "record_id": 10000001,
        "source_file": "CPT_1001_b.xlsx",
        "source_sheet": "HIDDENCPTSHEET",
        "source_location": "HIDDENCPTLOCATION",
        "min_depth_m": 0.02,
        "max_depth_m": 32.0,
        "assumed_gwl_m": 2.0,
        "assumed_gwl_kind": "assumed",
        "termination_as_written": "HIDDENTERMINATION",
    },
    {
        "cpt_id": 20000003,
        "record_id": 10000003,
        "source_file": "CPT_1003.csv",
        "min_depth_m": 0.01,
        "max_depth_m": 4.0,
    },
]

# cpt_id, depth_m, qc_mpa, fs_mpa, u2_mpa (None where the file has no value)
CPT_READINGS = [
    (20000001, 0.02, 1.0, 0.01, 0.001),
    (20000001, 7.5, 5.0, 0.05, 0.07),
    (20000001, 15.0, 9.0, 0.09, 0.14),
    (20000002, 0.02, 1.0, 0.01, None),
    (20000002, 16.0, 6.0, 0.06, None),
    (20000002, 32.0, 12.0, 0.12, None),
    (20000003, 0.01, 0.5, 0.005, 0.0),
    (20000003, 4.0, 2.0, None, 0.03),
]

# How the trace of a sounding was read from its file: the headers as written
# and the marks of the reader, none of which is shown.
CPT_TRACE_SOURCES = [
    {
        "cpt_id": 20000001,
        "depth_header_as_written": "HIDDENDEPTHHEADER",
        "qc_header_as_written": "HIDDENQCHEADER",
        "fs_header_as_written": "HIDDENFSHEADER",
        "u2_header_as_written": "HIDDENU2HEADER",
        "reader_marks": "HIDDENCPTMARKS",
    },
]

# A value a reader found beside a sounding, and the value of the sounding it
# gave. Nothing of the table finding is shown.
FINDINGS = [
    {
        "finding_id": 1,
        "record_id": 10000001,
        "test_kind": "cpt",
        "source_file": "HIDDENFINDINGFILE.pdf",
        "source_sheet": "HIDDENFINDINGSHEET",
        "label_row": 3,
        "label_column": 1,
        "quantity": "groundwater level",
        "value": 1.7,
        "kind": "measured",
        "label_as_written": "HIDDENLABEL",
        "value_as_written": "HIDDENVALUE",
        "note": "HIDDENNOTE",
    },
]
# test_kind, test_id, finding_id, quantity
VALUE_SOURCES = [("cpt", 20000001, 1, "groundwater level")]

# Three velocity profiles and two dilatometer tests. Record 1001 holds a
# profile of S waves read in intervals beside its sounding; record 1007 holds
# a profile of S waves and one of P waves, read at points, and two dilatometer
# tests, one of them with every optional fact and one with none.
VELOCITY_PROFILES = [
    {
        "velocity_profile_id": 40000001,
        "record_id": 10000001,
        "wave_type": "S",
        "depth_kind": "interval",
        "sounding_match": "matched",
        "source_file": "CPT_1001_a.xlsx",
        "source_sheet": "HIDDENVSSHEET",
        "source_column": "HIDDENVSCOLUMN",
        "source_location": "HIDDENVSLOCATION",
        "source_kind": "file of the investigation",
        "test_comment": "HIDDENVSCOMMENT",
    },
    {
        "velocity_profile_id": 40000002,
        "record_id": 10000007,
        "wave_type": "S",
        "depth_kind": "point",
        "sounding_match": "only",
        "source_file": "DMT_1007.xlsx",
        "source_column": "HIDDENVSCOLUMN",
        "source_kind": "file of the investigation",
    },
    {
        "velocity_profile_id": 40000003,
        "record_id": 10000007,
        "wave_type": "P",
        "depth_kind": "point",
        "sounding_match": "unmatched",
        "source_file": "DMT_1007 <b>.xlsx",
        "source_column": "HIDDENVSCOLUMN",
        "source_kind": "file of the investigation",
    },
]
# velocity_profile_id, reading_number, top_depth_m, bottom_depth_m, depth_m,
# velocity_m_per_s, lower_bound_m_per_s, upper_bound_m_per_s
VELOCITY_READINGS = [
    (40000001, 1, 0.0, 5.0, None, 150.0, None, None),
    (40000001, 2, 5.0, 10.0, None, 200.0, None, None),
    (40000001, 3, 12.0, 15.0, None, 260.0, None, None),
    (40000002, 1, None, None, 1.0, 120.0, 110.0, 135.0),
    (40000002, 2, None, None, 2.0, 140.0, None, None),
    (40000002, 3, None, None, 3.0, 160.0, 150.0, 175.0),
    (40000003, 1, None, None, 1.0, 1400.0, None, None),
    (40000003, 2, None, None, 2.0, 1500.0, None, None),
]

DILATOMETERS = [
    {
        "dilatometer_id": 50000001,
        "record_id": 10000007,
        "sounding_match": "only",
        "source_file": "DMT_1007.xlsx",
        "source_sheet": "HIDDENDMTSHEET",
        "test_name": "HIDDENDMTNAME",
        "push": "HIDDENDMTPUSH",
        "source_kind": "file of the investigation",
        "membrane_calibration_a_kpa": 15.0,
        "membrane_calibration_b_kpa": 40.0,
        "test_comment": "HIDDENDMTCOMMENT",
        "reader_marks": "HIDDENDMTMARKS",
        "measured_gwl_m": 1.2,
        "measured_gwl_kind": "measured",
        "predrill_depth_m": 0.5,
    },
    {
        "dilatometer_id": 50000002,
        "record_id": 10000007,
        "sounding_match": "unmatched",
        "source_file": "DMT_1007_b.xlsx",
        "source_kind": "file of the investigation",
    },
]
# dilatometer_id, reading_number, depth_m, a_kpa, b_kpa, c_kpa, p0_kpa, p1_kpa,
# p2_kpa
DILATOMETER_READINGS = [
    (50000001, 1, 1.0, 100.0, 200.0, None, 105.0, 190.0, None),
    (50000001, 2, 2.0, 120.0, 240.0, None, 126.0, None, None),
    (50000002, 1, 1.5, None, None, None, 80.0, 150.0, None),
]

BOREHOLES = [
    {
        "borehole_id": 30000001,
        "record_id": 10000002,
        "source_file": "BH_1002.ags",
        "source_file_kind": "AGS",
        "spt_source_file": "BH_1002.ags",
        "soil_source_file": "BH_1002.ags",
        "hammer_efficiency_percent": 75.0,
        "measured_gwl_m": 2.5,
        "borehole_diameter_mm": 100.0,
    },
    {
        "borehole_id": 30000002,
        "record_id": 10000004,
        "source_file": "BH_1004.pdf",
        "source_file_kind": "PDF",
        "soil_source_file": "BH_1004.pdf",
    },
    {
        "borehole_id": 30000003,
        "record_id": 10000006,
        "source_file": "BH_1006 <b>.pdf",
        "source_file_kind": "PDF",
        "spt_source_file": "BH_1006 <b>.pdf",
    },
]

SPT_TESTS = [
    {
        "borehole_id": 30000001,
        "test_number": 1,
        "depth_m": 1.5,
        "n_value": 12,
        "main_as_written": "12",
    },
    {
        "borehole_id": 30000001,
        "test_number": 2,
        "depth_m": 3.0,
        "refusal": "in the main drive",
        "main_drive_blows": 50,
        "main_drive_penetration_mm": 75.0,
        "main_as_written": "50/75mm",
    },
    {
        "borehole_id": 30000001,
        "test_number": 3,
        "depth_m": 4.5,
        "n_value": 30,
        "reported_as_written": "5/6//7/7/8/8",
    },
    {"borehole_id": 30000003, "test_number": 1, "depth_m": 2.0, "n_value": 5},
    {"borehole_id": 30000003, "test_number": 2, "depth_m": 4.0, "n_value": 0},
]

# borehole_id, layer_number, top_depth_m, bottom_depth_m
SOIL_LAYERS = [
    (30000001, 1, 0.0, 2.0),
    (30000001, 2, 2.0, None),
    (30000002, 1, 0.0, 1.0),
]

# borehole_id, layer_number, soil_type
SOIL_LAYER_TYPES = [
    (30000001, 1, "sand"),
    (30000001, 1, "silt"),
    (30000001, 2, "gravel"),
    (30000002, 1, "clay"),
]

# table_name, column_name, word, meaning
VOCABULARY = [
    (
        "cpt",
        "termination_class",
        "target depth",
        "The sounding reached the depth it was meant to.",
    ),
    (
        "cpt",
        "measured_gwl_kind",
        "measured",
        "The file says the level was measured (dipped).",
    ),
    (
        "cpt",
        "assumed_gwl_kind",
        "assumed",
        "The file says the level was assumed.",
    ),
]

# ------------------------------------------------------------ site_context.db

# record_id, region, district, city, suburb
PLACE_NAMES = [
    (10000001, "Canterbury", "Christchurch City", "Christchurch", "Central City"),
    (10000002, "Canterbury", "Christchurch City", "Christchurch", "Central City"),
    (10000003, "North Auckland", "Auckland", "Auckland", None),
    (10000004, "Canterbury", "Christchurch City", "Christchurch", "Central City"),
    (10000005, "Canterbury", "Christchurch City", "Christchurch", "Central City"),
    (10000006, "Wellington", "Wellington City", "Wellington", "Te Aro"),
    (10000007, "Wellington", "Wellington City", "Wellington", "Te Aro"),
]

# model, quantity, unit
MODELS = [
    ("foster_2019_vs30", "Vs30", "m/s"),
    ("foster_2019_vs30_stddev", "standard deviation of ln Vs30", None),
    ("westerhoff_2018_gwl", "groundwater depth", "m"),
    ("nlm_2025_gwl", "groundwater depth", "m"),
    ("nlm_2025_gwl_stddev", "standard deviation of the groundwater depth", "m"),
]

# The records that have model values (1003 and 1007 have none), and the values.
RECORDS_WITH_MODEL_VALUES = [10000001, 10000002, 10000004, 10000005, 10000006]
MODEL_VALUES = {
    "foster_2019_vs30": 250.0,
    "foster_2019_vs30_stddev": 0.35,
    "westerhoff_2018_gwl": 1.2,
    "nlm_2025_gwl": 1.5,
    "nlm_2025_gwl_stddev": 0.4,
}

# ---------------------------------------------------------- vs30_estimates.db

# method, kind. The order is the order of insertion.
VS30_METHODS = [
    ("andrus_2007_pleistocene", "cpt to vs"),
    ("mcgann_2015", "cpt to vs"),
    ("brandenberg_2010", "spt to vs"),
    ("kwak_2015", "spt to vs"),
    ("direct", "vs to vs30"),
    ("boore_2004", "vs to vs30"),
    ("boore_2011", "vs to vs30"),
]

# test_kind, test_id, record_id, water_depth_m, water_depth_origin, then the
# columns of a CPT (net_area_ratio, ..._origin, readings_without_pore_pressure)
# or of a borehole (hammer ratio and its origin, diameter and its origin,
# tests_refused, tests_with_n_zero, has_soil_log), and the deepest reading.
VS30_INPUTS = [
    ("cpt", 20000001, 10000001, 1.7, "measured or stated", (0.8, "the file", 0), 15.0),
    ("cpt", 20000002, 10000001, 1.5, "model", (0.8, "default", 3), 32.0),
    ("cpt", 20000003, 10000003, 1.5, "model", (0.8, "default", 0), 4.0),
    ("borehole", 30000001, 10000002, 1.5, "model", (75.0, "the file", 100.0, "the file", 1, 0, 1), 4.5),
    ("borehole", 30000003, 10000006, 1.5, "model", (60.0, "default", 65.0, "default", 0, 1, 0), 4.0),
]  # fmt: skip

NOT_30 = "the profile does not reach 30 m"
REACHES_30 = "the profile reaches 30 m"
UNDER_10 = "the profile is shallower than 10 m"
UNDER_5 = "the profile is shallower than 5 m"
FEW = "fewer than 2 usable readings"

# For each test and correlation, what each of the three vs to vs30 methods gave:
# either (vs30_m_per_s, ln_stddev) or the reason it was not eligible.
# Order of the methods: direct, boore_2004, boore_2011.
ESTIMATES = {
    (20000001, "andrus_2007_pleistocene"): [NOT_30, (200.0, 0.2), (240.0, 0.25)],
    (20000001, "mcgann_2015"): [NOT_30, (210.0, 0.2), (250.0, 0.25)],
    (20000002, "andrus_2007_pleistocene"): [(300.0, 0.1), REACHES_30, REACHES_30],
    (20000002, "mcgann_2015"): [(310.0, 0.1), REACHES_30, REACHES_30],
    (20000003, "andrus_2007_pleistocene"): [NOT_30, UNDER_10, UNDER_5],
    (20000003, "mcgann_2015"): [NOT_30, UNDER_10, UNDER_5],
    (30000001, "brandenberg_2010"): [NOT_30, UNDER_10, (220.0, 0.3)],
    (30000001, "kwak_2015"): [NOT_30, (190.0, 0.3), (230.0, 0.3)],
    (30000003, "brandenberg_2010"): [FEW, FEW, FEW],
    (30000003, "kwak_2015"): [FEW, FEW, FEW],
}
VS30_TO_VS30_METHODS = ["direct", "boore_2004", "boore_2011"]

# The profile that one estimate took: (test, correlation, method) to
# profile_top_m, profile_depth_m and largest_gap_m. The other estimates have none.
PROFILES = {(20000001, "andrus_2007_pleistocene", "boore_2004"): (0.02, 15.0, 7.5)}

# ------------------------------------------------------------------- helpers


def insert(conn: sqlite3.Connection, table: str, row: dict) -> None:
    """Insert one row given as column name to value."""
    names = ", ".join(row)
    marks = ", ".join("?" for _ in row)
    conn.execute(f"INSERT INTO {table} ({names}) VALUES ({marks})", tuple(row.values()))


def open_new(path: Path, schema_file: str) -> sqlite3.Connection:
    """Make an empty database of the tables in a schema file."""
    conn = sqlite3.connect(path)
    # A database of the tests need not survive a crash of the machine, and
    # waiting for the disk on every statement made the tests very slow.
    conn.execute("PRAGMA synchronous = OFF")
    conn.executescript((FIXTURES / schema_file).read_text())
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


def insert_build_info(
    conn: sqlite3.Connection, build_id: str, role: str, schema_version: int
) -> None:
    insert(
        conn,
        "build_info",
        {
            "build_id": build_id,
            "role": role,
            "schema_version": schema_version,
            "package_version": PACKAGE_VERSION,
            "git_commit": GIT_COMMIT,
            "built_at": BUILT_AT,
            "catalog": "catalog.csv.gz sha256:0",
            "settings": "{}",
        },
    )


# ------------------------------------------------------------------ the files


def make_curated(path: Path, build_id: str, role: str, schema_version: int) -> None:
    conn = open_new(path, "curated.sql")
    for rid, source_id, kind, name, date, lat, lon, merged in RECORDS:
        insert(
            conn,
            "record",
            {
                "record_id": rid,
                "source": "nzgd",
                "source_record_id": source_id,
                "source_type": kind,
                "investigation_name": name,
                "investigation_date": date,
                "latitude": lat,
                "longitude": lon,
                "position_origin": "listed latitude and longitude",
                "source_created_at": "2025-03-01T00:00:00Z",
                "source_modified_at": "2026-07-09T00:00:00Z",
                "source_status": "listed",
                "merged_into_record_id": merged,
            },
        )
    readings_of = {}
    for cpt_id, *_ in CPT_READINGS:
        readings_of[cpt_id] = readings_of.get(cpt_id, 0) + 1
    for cpt in CPTS:
        insert(
            conn,
            "cpt",
            {
                **cpt,
                "trace_origin": "file of the investigation",
                "reading_count": readings_of[cpt["cpt_id"]],
            },
        )
    numbers = {}
    for cpt_id, depth, qc, fs, u2 in CPT_READINGS:
        numbers[cpt_id] = numbers.get(cpt_id, 0) + 1
        insert(
            conn,
            "cpt_reading",
            {
                "cpt_id": cpt_id,
                "reading_number": numbers[cpt_id],
                "depth_m": depth,
                "qc_mpa": qc,
                "fs_mpa": fs,
                "u2_mpa": u2,
            },
        )
    for trace_source in CPT_TRACE_SOURCES:
        insert(conn, "cpt_trace_source", trace_source)
    for finding in FINDINGS:
        insert(conn, "finding", finding)
    for test_kind, test_id, finding_id, quantity in VALUE_SOURCES:
        insert(
            conn,
            "value_source",
            {
                "test_kind": test_kind,
                "test_id": test_id,
                "finding_id": finding_id,
                "quantity": quantity,
            },
        )
    for profile in VELOCITY_PROFILES:
        insert(conn, "velocity_profile", profile)
    for row in VELOCITY_READINGS:
        insert(
            conn,
            "velocity_reading",
            dict(
                zip(
                    (
                        "velocity_profile_id",
                        "reading_number",
                        "top_depth_m",
                        "bottom_depth_m",
                        "depth_m",
                        "velocity_m_per_s",
                        "lower_bound_m_per_s",
                        "upper_bound_m_per_s",
                    ),
                    row,
                )
            ),
        )
    for dilatometer in DILATOMETERS:
        insert(conn, "dilatometer", dilatometer)
    for row in DILATOMETER_READINGS:
        insert(
            conn,
            "dilatometer_reading",
            dict(
                zip(
                    (
                        "dilatometer_id",
                        "reading_number",
                        "depth_m",
                        "a_kpa",
                        "b_kpa",
                        "c_kpa",
                        "p0_kpa",
                        "p1_kpa",
                        "p2_kpa",
                    ),
                    row,
                )
            ),
        )
    for borehole in BOREHOLES:
        insert(conn, "borehole", borehole)
    for spt in SPT_TESTS:
        insert(conn, "spt_test", spt)
    for borehole_id, number, top, bottom in SOIL_LAYERS:
        insert(
            conn,
            "soil_layer",
            {
                "borehole_id": borehole_id,
                "layer_number": number,
                "top_depth_m": top,
                "bottom_depth_m": bottom,
            },
        )
    for borehole_id, number, soil_type in SOIL_LAYER_TYPES:
        insert(
            conn,
            "soil_layer_type",
            {
                "borehole_id": borehole_id,
                "layer_number": number,
                "soil_type": soil_type,
            },
        )
    insert(
        conn,
        "curation_run",
        {
            "run_id": 1,
            "started_at": CURATION_STARTED_AT,
            "package_version": PACKAGE_VERSION,
            "git_commit": GIT_COMMIT,
            "settings": "{}",
        },
    )
    for table_name, column_name, word, meaning in VOCABULARY:
        insert(
            conn,
            "vocabulary",
            {
                "table_name": table_name,
                "column_name": column_name,
                "word": word,
                "meaning": meaning,
            },
        )
    insert_build_info(conn, build_id, role, schema_version)
    conn.commit()
    conn.close()


def make_site_context(path: Path, build_id: str) -> None:
    conn = open_new(path, "site_context.sql")
    for rid, region, district, city, suburb in PLACE_NAMES:
        insert(
            conn,
            "record_place_name",
            {
                "record_id": rid,
                "region": region,
                "district": district,
                "city": city,
                "suburb": suburb,
            },
        )
    for model, quantity, unit in MODELS:
        insert(
            conn,
            "model",
            {
                "model": model,
                "quantity": quantity,
                "unit": unit,
                "raster_file": f"{model}.tif",
                "raster_sha256": "sha256:0",
            },
        )
    for rid in RECORDS_WITH_MODEL_VALUES:
        for model, value in MODEL_VALUES.items():
            insert(
                conn,
                "record_model_value",
                {"record_id": rid, "model": model, "value": value},
            )
    insert_build_info(conn, build_id, "site context", 3)
    conn.commit()
    conn.close()


def make_vs30(
    path: Path,
    build_id: str,
    curated_build_id: str,
    curation_started_at: str,
    shape_version: int,
) -> None:
    conn = open_new(path, "vs30_estimates.sql")
    insert(
        conn,
        "vs30_run",
        {
            "run_id": 1,
            "made_at": BUILT_AT,
            "package_version": PACKAGE_VERSION,
            "git_commit": GIT_COMMIT,
            "shape_version": shape_version,
            "curated_build_id": curated_build_id,
            "curation_started_at": curation_started_at,
            "settings": "{}",
            "max_profile_start_m": 3.0,
            "max_profile_gap_m": 5.0,
        },
    )
    for method, kind in VS30_METHODS:
        insert(
            conn,
            "vs30_method",
            {
                "method": method,
                "kind": kind,
                "citation": f"{method} citation",
                "checked_against": "the paper",
                "valid_range": f"{method} range",
                "note": f"{method} note",
            },
        )
    for kind, test_id, rid, water, origin, extra, deepest in VS30_INPUTS:
        row = {
            "test_kind": kind,
            "test_id": test_id,
            "record_id": rid,
            "water_depth_m": water,
            "water_depth_origin": origin,
            "readings_used": 3,
            "readings_left_out": 0,
            "deepest_reading_m": deepest,
        }
        if kind == "cpt":
            ratio, ratio_origin, no_pore_pressure = extra
            row.update(
                net_area_ratio=ratio,
                net_area_ratio_origin=ratio_origin,
                readings_above_predrill=0,
                readings_with_default_unit_weight=0,
                readings_without_pore_pressure=no_pore_pressure,
            )
        else:
            hammer, hammer_origin, diameter, diameter_origin, refused, zero, log = extra
            row.update(
                hammer_energy_ratio_percent=hammer,
                hammer_energy_ratio_origin=hammer_origin,
                borehole_diameter_mm=diameter,
                borehole_diameter_origin=diameter_origin,
                tests_refused=refused,
                tests_with_n_50_or_more=0,
                tests_with_n_zero=zero,
                tests_with_n_zero_not_used=0,
                tests_unusable=0,
                tests_in_gravel=0,
                tests_in_other_soil=0,
                tests_in_layer_of_several_soils=0,
                tests_in_a_gap_of_the_log=0,
                tests_outside_the_log=0,
                has_soil_log=log,
            )
        insert(conn, "vs30_input", row)
    kind_of = {test_id: kind for kind, test_id, *_ in VS30_INPUTS}
    for (test_id, vs_method), results in ESTIMATES.items():
        for vs30_method, result in zip(VS30_TO_VS30_METHODS, results):
            row = {
                "test_kind": kind_of[test_id],
                "test_id": test_id,
                "vs_method": vs_method,
                "vs30_method": vs30_method,
                "readings_used": 3,
            }
            if isinstance(result, tuple):
                row.update(
                    outcome="estimated", vs30_m_per_s=result[0], ln_stddev=result[1]
                )
            else:
                row.update(outcome="not eligible", reason=result)
            profile = PROFILES.get((test_id, vs_method, vs30_method))
            if profile is not None:
                row.update(
                    profile_top_m=profile[0],
                    profile_depth_m=profile[1],
                    largest_gap_m=profile[2],
                )
            insert(conn, "vs30_estimate", row)
    insert_build_info(conn, build_id, "vs30 estimates", shape_version)
    conn.commit()
    conn.close()


def make_data_dir(
    folder: Path,
    *,
    curated_build_id: str = BUILD_ID,
    context_build_id: str = BUILD_ID,
    vs30_build_id: str = BUILD_ID,
    vs30_curated_build_id: str = BUILD_ID,
    vs30_curation_started_at: str = CURATION_STARTED_AT,
    curated_role: str = "curated",
    curated_schema_version: int = 3,
    vs30_shape_version: int = 2,
) -> Path:
    """Make the folder with the three databases; each keyword changes one stamp."""
    folder.mkdir(parents=True)
    make_curated(
        folder / "curated.db", curated_build_id, curated_role, curated_schema_version
    )
    make_site_context(folder / "site_context.db", context_build_id)
    make_vs30(
        folder / "vs30_estimates.db",
        vs30_build_id,
        vs30_curated_build_id,
        vs30_curation_started_at,
        vs30_shape_version,
    )
    return folder


# A comment of a test that speaks of improved ground. It begins with a marker
# of NEVER_SHOWN, so that a test can see that the comment is never shown.
IMPROVED_GROUND_COMMENT = "HIDDENVSCOMMENT beside improved ground"


def give_cautions_of_improved_ground(folder: Path) -> None:
    """Change the made-up data of ``folder`` so that it holds each caution of
    improved ground.

    - Profile 40000001 moves to record 1002, which NZGD lists as a borehole
      (type RC): most likely a crosshole test.
    - Profile 40000003, which is unmatched, moves to record 1006, of the type
      SNC: most likely a crosshole test too, which may also belong to another
      investigation.
    - Profile 40000002 and dilatometer test 50000001 get a comment that speaks
      of improved ground.
    - Dilatometer test 50000002, which is unmatched, gets a comment that speaks
      of unimproved ground only, which is no caution.
    """
    with sqlite3.connect(folder / "curated.db") as conn:
        for record_id, profile_id in ((10000002, 40000001), (10000006, 40000003)):
            conn.execute(
                "UPDATE velocity_profile SET record_id = ? "
                "WHERE velocity_profile_id = ?",
                (record_id, profile_id),
            )
        conn.execute(
            "UPDATE velocity_profile SET test_comment = ? "
            "WHERE velocity_profile_id = 40000002",
            (IMPROVED_GROUND_COMMENT,),
        )
        conn.execute(
            "UPDATE dilatometer SET test_comment = ? WHERE dilatometer_id = 50000001",
            (IMPROVED_GROUND_COMMENT,),
        )
        conn.execute(
            "UPDATE dilatometer SET test_comment = 'unimproved ground' "
            "WHERE dilatometer_id = 50000002"
        )
    conn.close()
