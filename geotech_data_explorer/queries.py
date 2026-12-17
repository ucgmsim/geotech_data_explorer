"""All the SQL of the app.

The tests of the map, and the cautions of its velocity profiles and
dilatometer tests; a record with its soundings, velocity profiles and
dilatometer tests and their readings, its boreholes with their SPT tests and
soil layers, and the Vs30 estimates of each test with what they took; and, for
the help page, the place names, the words of a column and the Vs30 methods.
"""

import sqlite3

import numpy as np
import pandas as pd

from geotech_data_explorer.fields import FIELDS, NUMBER_FIELDS, TEXT_FIELDS

BOORE_METHODS = ("boore_2004", "boore_2011")

# The columns that hold whole numbers: the ids and the count of readings. Of
# these, cpt_id is empty for a borehole and borehole_id for a sounding.
_WHOLE_NUMBER_COLUMNS = ("nzgd_id", "test_id", "cpt_id", "borehole_id", "reading_count")

# The models whose value at each record site_context.db holds.
_MODELS = (
    "foster_2019_vs30",
    "foster_2019_vs30_stddev",
    "westerhoff_2018_gwl",
    "nlm_2025_gwl",
    "nlm_2025_gwl_stddev",
)

_RECORD_FACTS = """
    r.record_id,
    CAST(r.source_record_id AS INTEGER) AS nzgd_id,
    r.source_type,
    r.investigation_name,
    r.investigation_date,
    r.source_created_at,
    r.source_modified_at,
    r.latitude,
    r.longitude,
    p.region, p.district, p.city, p.suburb
"""

_RECORD_COLUMNS = _RECORD_FACTS + "".join(f", m.{model}" for model in _MODELS)

_PLACE_JOIN = """
    LEFT JOIN context.record_place_name p ON p.record_id = r.record_id
"""

# The view record_model_values adds up the whole of record_model_value. That
# suits the soundings and boreholes of the map, which are many; record() reads
# its one record's rows.
_CONTEXT_JOINS = (
    _PLACE_JOIN
    + """
    LEFT JOIN context.record_model_values m ON m.record_id = r.record_id
"""
)


def _context_joins_of(table: str) -> str:
    """Give the joins of the place names and the model values of a record, for
    the records of ``table`` alone.

    The velocity profiles and the dilatometer tests are on few records, so
    the values of the models are added up for these records only, in the
    same columns as the view record_model_values gives.
    """
    columns = ",\n".join(
        f"max(CASE WHEN model = '{model}' THEN value END) AS {model}"
        for model in _MODELS
    )
    return (
        _PLACE_JOIN
        + f"""
    LEFT JOIN (
        SELECT record_id,
            {columns}
        FROM context.record_model_value
        WHERE record_id IN (SELECT record_id FROM {table})
        GROUP BY record_id
    ) m ON m.record_id = r.record_id
"""
    )


_CPT_SQL = f"""
SELECT {_RECORD_COLUMNS},
    'CPT' AS type_prefix, 'cpt' AS test_kind,
    c.cpt_id AS test_id, c.cpt_id, NULL AS borehole_id,
    c.source_file, c.min_depth_m, c.max_depth_m, c.reading_count,
    c.measured_gwl_m, c.measured_gwl_kind, c.assumed_gwl_m, c.assumed_gwl_kind,
    c.predrill_depth_m, c.collapse_depth_m, c.cone_area_ratio, c.termination_class,
    NULL AS hammer_efficiency_percent, NULL AS borehole_diameter_mm,
    NULL AS casing_diameter_mm
FROM cpt c
JOIN record r ON r.record_id = c.record_id
{_CONTEXT_JOINS}
WHERE r.source = 'nzgd'
"""

_BOREHOLE_SQL = f"""
SELECT {_RECORD_COLUMNS},
    'BH' AS type_prefix, 'borehole' AS test_kind,
    b.borehole_id AS test_id, NULL AS cpt_id, b.borehole_id,
    b.source_file, s.min_depth_m, s.max_depth_m, s.reading_count,
    b.measured_gwl_m, NULL AS measured_gwl_kind, NULL AS assumed_gwl_m,
    NULL AS assumed_gwl_kind, NULL AS predrill_depth_m, NULL AS collapse_depth_m,
    NULL AS cone_area_ratio, NULL AS termination_class,
    b.hammer_efficiency_percent, b.borehole_diameter_mm, b.casing_diameter_mm
FROM borehole b
JOIN (
    SELECT borehole_id,
           min(depth_m) AS min_depth_m,
           max(depth_m) AS max_depth_m,
           count(*) AS reading_count
    FROM spt_test
    GROUP BY borehole_id
) s ON s.borehole_id = b.borehole_id
JOIN record r ON r.record_id = b.record_id
{_CONTEXT_JOINS}
WHERE r.source = 'nzgd'
"""

# The name of a record: CPT where it holds a sounding, else BH where it holds a
# borehole, else the type NZGD gives it. record() follows the same rule.
_RECORD_NAME_SQL = """
    CASE
        WHEN EXISTS (SELECT 1 FROM cpt WHERE cpt.record_id = r.record_id) THEN 'CPT'
        WHEN EXISTS (SELECT 1 FROM borehole WHERE borehole.record_id = r.record_id)
            THEN 'BH'
        ELSE r.source_type
    END || '_' || CAST(r.source_record_id AS INTEGER) AS record_name
"""

# The count of readings and the least and greatest depth of each velocity
# profile and each dilatometer test, as one piece of SQL for the map and the
# record page. A reading of one depth has no top and no bottom; the SQL takes
# its depth for both.
_VELOCITY_SUMMARY_SQL = """
    SELECT velocity_profile_id,
           min(coalesce(top_depth_m, depth_m)) AS min_depth_m,
           max(coalesce(bottom_depth_m, depth_m)) AS max_depth_m,
           count(*) AS reading_count
    FROM velocity_reading
    GROUP BY velocity_profile_id
"""

_DILATOMETER_SUMMARY_SQL = """
    SELECT dilatometer_id,
           min(depth_m) AS min_depth_m,
           max(depth_m) AS max_depth_m,
           count(*) AS reading_count
    FROM dilatometer_reading
    GROUP BY dilatometer_id
"""

_VELOCITY_SQL = f"""
SELECT {_RECORD_COLUMNS}, {_RECORD_NAME_SQL},
    CASE v.wave_type WHEN 'S' THEN 'VS' ELSE 'VP' END AS type_prefix,
    'velocity_profile' AS test_kind,
    v.velocity_profile_id AS test_id, NULL AS cpt_id, NULL AS borehole_id,
    v.source_file, s.min_depth_m, s.max_depth_m,
    coalesce(s.reading_count, 0) AS reading_count,
    NULL AS measured_gwl_m, NULL AS measured_gwl_kind, NULL AS assumed_gwl_m,
    NULL AS assumed_gwl_kind, NULL AS predrill_depth_m, NULL AS collapse_depth_m,
    NULL AS cone_area_ratio, NULL AS termination_class,
    NULL AS hammer_efficiency_percent, NULL AS borehole_diameter_mm,
    NULL AS casing_diameter_mm
FROM velocity_profile v
LEFT JOIN ({_VELOCITY_SUMMARY_SQL}) s
    ON s.velocity_profile_id = v.velocity_profile_id
JOIN record r ON r.record_id = v.record_id
{_context_joins_of("velocity_profile")}
WHERE r.source = 'nzgd'
"""

_DILATOMETER_SQL = f"""
SELECT {_RECORD_COLUMNS}, {_RECORD_NAME_SQL},
    'DMT' AS type_prefix, 'dilatometer' AS test_kind,
    d.dilatometer_id AS test_id, NULL AS cpt_id, NULL AS borehole_id,
    d.source_file, s.min_depth_m, s.max_depth_m,
    coalesce(s.reading_count, 0) AS reading_count,
    d.measured_gwl_m, d.measured_gwl_kind, d.assumed_gwl_m, d.assumed_gwl_kind,
    d.predrill_depth_m, d.collapse_depth_m, NULL AS cone_area_ratio,
    NULL AS termination_class, NULL AS hammer_efficiency_percent,
    NULL AS borehole_diameter_mm, NULL AS casing_diameter_mm
FROM dilatometer d
LEFT JOIN ({_DILATOMETER_SUMMARY_SQL}) s
    ON s.dilatometer_id = d.dilatometer_id
JOIN record r ON r.record_id = d.record_id
{_context_joins_of("dilatometer")}
WHERE r.source = 'nzgd'
"""


# Some velocity profiles and dilatometer tests were measured in or beside
# improved ground, in trials of ground improvement, and are not of natural
# ground. The comment in the file says which, and it is never shown. This rule,
# used by the record page, the downloads and the map, gives each test one of
# three words, in a column called improvement:
# - crosshole: a velocity profile on a record that NZGD does not list as a
#   sounding (CPT, SCP or DMT). It is most likely a crosshole test, and about
#   half of these were measured in or beside improved ground.
# - comment: else, a test whose comment speaks of improvement ("unimproved"
#   does not count). Only this yes or no leaves the database, not the comment.
# - NULL: neither.
def _improvement_sql(alias: str, test_kind: str) -> str:
    """Give the SQL of the improvement word of a test of ``test_kind``.

    ``alias`` names the table of the test in the query. For a velocity
    profile, its record must be joined as ``r``.
    """
    crosshole = ""
    if test_kind == "velocity_profile":
        crosshole = "WHEN r.source_type NOT IN ('CPT', 'SCP', 'DMT') THEN 'crosshole'"
    return f"""
        CASE {crosshole}
            WHEN replace(lower({alias}.test_comment), 'unimproved', '')
                LIKE '%improv%' THEN 'comment'
        END"""


_CAUTION_SQL = f"""
SELECT 'velocity_profile' AS test_kind, v.velocity_profile_id AS test_id,
    v.sounding_match,
    {_improvement_sql("v", "velocity_profile")} AS improvement
FROM velocity_profile v
JOIN record r ON r.record_id = v.record_id
WHERE r.source = 'nzgd'
UNION ALL
SELECT 'dilatometer', d.dilatometer_id, d.sounding_match,
    {_improvement_sql("d", "dilatometer")}
FROM dilatometer d
JOIN record r ON r.record_id = d.record_id
WHERE r.source = 'nzgd'
ORDER BY test_id
"""

# What the downloads and the map say of a test that needs care.
_IMPROVED_GROUND = "may be of improved ground"
_ANOTHER_INVESTIGATION = "may belong to another investigation"

_ESTIMATE_SQL = """
SELECT test_kind, test_id, vs_method, vs30_method, vs30_m_per_s, ln_stddev
FROM vs30.vs30_estimate
WHERE outcome = 'estimated'
  AND vs_method IN (?, ?)
  AND vs30_method IN ('direct', ?)
"""


def vs30_methods(conn: sqlite3.Connection, kind: str) -> list[str]:
    """Give the Vs30 methods of one kind, in the order of the table.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    kind : str
        ``"cpt to vs"`` or ``"spt to vs"``.

    Returns
    -------
    list[str]
        The names of the methods.
    """
    rows = conn.execute(
        "SELECT method FROM vs30.vs30_method WHERE kind = ? ORDER BY rowid", (kind,)
    )
    return [row[0] for row in rows]


def _check_option(value: str, allowed: list[str] | tuple[str, ...]) -> None:
    if value not in allowed:
        raise ValueError(f"Unknown option: {value}")


def _best_estimates(
    conn: sqlite3.Connection, cpt_method: str, spt_method: str, boore_method: str
) -> pd.DataFrame:
    """Give one estimate for each test: the direct one if there is one, else Boore's."""
    estimates = pd.read_sql_query(
        _ESTIMATE_SQL, conn, params=(cpt_method, spt_method, boore_method)
    )
    chosen = np.where(estimates["test_kind"] == "cpt", cpt_method, spt_method)
    estimates = estimates[estimates["vs_method"] == chosen].copy()
    estimates["_rank"] = (estimates["vs30_method"] != "direct").astype(int)
    estimates = estimates.sort_values(["test_kind", "test_id", "_rank"])
    estimates = estimates.drop_duplicates(["test_kind", "test_id"])
    return estimates[
        ["test_kind", "test_id", "vs30_method", "vs30_m_per_s", "ln_stddev"]
    ].rename(columns={"vs30_m_per_s": "vs30", "ln_stddev": "vs30_ln_stddev"})


def map_tests(
    conn: sqlite3.Connection, cpt_vs_method: str, spt_vs_method: str, boore_method: str
) -> pd.DataFrame:
    """Give one row for each sounding and each borehole with an SPT test.

    Only records of source ``nzgd`` are included. The Vs30 of a test is the
    ``direct`` estimate of the chosen correlation if there is one, else the
    estimate of ``boore_method``, else empty.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    cpt_vs_method : str
        The correlation used for soundings.
    spt_vs_method : str
        The correlation used for boreholes.
    boore_method : str
        One of ``BOORE_METHODS``.

    Returns
    -------
    pd.DataFrame
        A column for every field of ``FIELDS`` and also ``record_id``.

    Raises
    ------
    ValueError
        If a method is not one of those the database knows for its kind.
    """
    _check_option(cpt_vs_method, vs30_methods(conn, "cpt to vs"))
    _check_option(spt_vs_method, vs30_methods(conn, "spt to vs"))
    _check_option(boore_method, BOORE_METHODS)

    tests = pd.read_sql_query(_CPT_SQL + " UNION ALL " + _BOREHOLE_SQL, conn)
    # The estimates are read with one query and joined here, because joining
    # them inside SQLite makes it scan all the estimates for each test.
    estimates = _best_estimates(conn, cpt_vs_method, spt_vs_method, boore_method)
    tests = tests.merge(estimates, on=["test_kind", "test_id"], how="left")

    tests["record_name"] = tests["type_prefix"] + "_" + tests["nzgd_id"].astype(str)
    return _in_the_types_of_the_fields(tests)


def other_tests(conn: sqlite3.Connection) -> pd.DataFrame:
    """Give one row for each velocity profile and each dilatometer test.

    Only records of source ``nzgd`` are included. The rows have the columns
    and types of ``map_tests``; the Vs30 and all that comes of it is empty,
    as are ``cpt_id`` and ``borehole_id``.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.

    Returns
    -------
    pd.DataFrame
        A column for every field of ``FIELDS`` and also ``record_id``, ordered
        by ``test_id``; empty if there are no such tests.
    """
    tests = pd.read_sql_query(
        _VELOCITY_SQL + " UNION ALL " + _DILATOMETER_SQL + " ORDER BY test_id", conn
    )
    for name in ("vs30_method", "vs30", "vs30_ln_stddev"):
        tests[name] = np.nan
    return _in_the_types_of_the_fields(tests)


def caution(improvement: str | None, sounding_match: str) -> str:
    """Give the caution of a velocity profile or a dilatometer test.

    Parameters
    ----------
    improvement : str or None
        The test's word of improved ground (see ``_improvement_sql``), or
        None where it has none.
    sounding_match : str
        How the test was given to its record.

    Returns
    -------
    str
        Empty, or "may be of improved ground" where the test has a word of
        improved ground, or "may belong to another investigation" where it is
        ``unmatched``, or both joined by "; ".
    """
    parts = []
    if pd.notna(improvement):
        parts.append(_IMPROVED_GROUND)
    if sounding_match == "unmatched":
        parts.append(_ANOTHER_INVESTIGATION)
    return "; ".join(parts)


def other_test_cautions(conn: sqlite3.Connection) -> pd.DataFrame:
    """Give the caution of each velocity profile and each dilatometer test.

    The map joins it to the rows of ``other_tests``, after its filter: it is
    not a field of the map.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.

    Returns
    -------
    pd.DataFrame
        The columns ``test_kind``, ``test_id`` and ``caution``, as ``caution``
        gives it; one row for each row of ``other_tests``, in its order.
    """
    found = pd.read_sql_query(_CAUTION_SQL, conn)
    found["caution"] = [
        caution(improvement, sounding_match)
        for improvement, sounding_match in zip(
            found["improvement"], found["sounding_match"], strict=True
        )
    ]
    # The type of test_id in other_tests, for the join.
    found["test_id"] = found["test_id"].astype("Int64")
    return found[["test_kind", "test_id", "caution"]]


def _in_the_types_of_the_fields(tests: pd.DataFrame) -> pd.DataFrame:
    """Give ``record_id`` and the fields of ``FIELDS`` from what SQL gave."""
    # A column with no value at all comes back as plain objects full of None.
    for name in NUMBER_FIELDS & set(tests.columns):
        tests[name] = pd.to_numeric(tests[name], errors="coerce").astype(float)
    # With no row at all, the ids would come back as objects.
    tests["record_id"] = tests["record_id"].astype("int64")
    tests["gwl_residual"] = tests["measured_gwl_m"] - tests["westerhoff_2018_gwl"]
    vs30 = tests["vs30"]
    foster = tests["foster_2019_vs30"]
    tests["vs30_available"] = np.isfinite(vs30) & (vs30 > 0)
    both = (vs30 > 0) & (foster > 0)
    # The logarithm is taken only where both values are above 0.
    tests["vs30_log_residual"] = np.log(vs30.where(both)) - np.log(foster.where(both))
    for name in TEXT_FIELDS:
        tests[name] = tests[name].astype("str")
    for name in _WHOLE_NUMBER_COLUMNS:
        tests[name] = tests[name].astype("Int64")
    columns = ["record_id"] + [field.name for field in FIELDS]
    return tests[columns]


def record(conn: sqlite3.Connection, nzgd_id: int) -> dict | None:
    """Give the facts of one record, or None if no record has that NZGD number.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    nzgd_id : int
        The NZGD number of the record.

    Returns
    -------
    dict or None
        The record, with a missing value as None.
    """
    # Matching the number as text uses the unique index of (source,
    # source_record_id); NZGD's numbers are written without leading zeros.
    cursor = conn.execute(
        f"""
        SELECT {_RECORD_FACTS},
            r.source_status,
            (SELECT CAST(t.source_record_id AS INTEGER) FROM record t
             WHERE t.record_id = r.merged_into_record_id) AS merged_into_nzgd_id,
            EXISTS (SELECT 1 FROM cpt WHERE cpt.record_id = r.record_id) AS has_cpt,
            EXISTS (SELECT 1 FROM borehole WHERE borehole.record_id = r.record_id)
                AS has_borehole
        FROM record r
        {_PLACE_JOIN}
        WHERE r.source = 'nzgd' AND r.source_record_id = ?
        """,
        (str(nzgd_id),),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    found = dict(zip([column[0] for column in cursor.description], row))
    values = dict(
        conn.execute(
            "SELECT model, value FROM context.record_model_value WHERE record_id = ?",
            (found["record_id"],),
        ).fetchall()
    )
    for model in _MODELS:
        found[model] = values.get(model)
    has_cpt = found.pop("has_cpt")
    has_borehole = found.pop("has_borehole")
    if has_cpt:
        prefix = "CPT"
    elif has_borehole:
        prefix = "BH"
    else:
        prefix = found["source_type"]
    found["record_name"] = f"{prefix}_{found['nzgd_id']}"
    return found


def merged_records(conn: sqlite3.Connection) -> set[int]:
    """Give the ``record_id`` of every record that NZGD merged into another.

    The page of such a record leads to the page of the record it was merged
    into.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.

    Returns
    -------
    set[int]
        The ``record_id`` of each merged record.
    """
    rows = conn.execute(
        "SELECT record_id FROM record WHERE merged_into_record_id IS NOT NULL"
    )
    return {row[0] for row in rows}


def soundings(conn: sqlite3.Connection, record_id: int) -> pd.DataFrame:
    """Give the soundings of a record, in the order of ``cpt_id``.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    record_id : int
        The ``record_id`` of the record, as ``record`` gives it.

    Returns
    -------
    pd.DataFrame
        One row for each sounding; empty if the record has none.
    """
    found = pd.read_sql_query(
        """
        SELECT cpt_id, source_file, trace_origin, min_depth_m, max_depth_m,
            reading_count, measured_gwl_m, measured_gwl_kind, assumed_gwl_m,
            assumed_gwl_kind, collapse_depth_m, predrill_depth_m,
            cone_area_ratio, termination_class
        FROM cpt
        WHERE record_id = ?
        ORDER BY cpt_id
        """,
        conn,
        params=(record_id,),
    )
    # A column with no value at all comes back as plain objects full of None.
    for name in (
        "min_depth_m",
        "max_depth_m",
        "measured_gwl_m",
        "assumed_gwl_m",
        "collapse_depth_m",
        "predrill_depth_m",
        "cone_area_ratio",
    ):
        found[name] = pd.to_numeric(found[name], errors="coerce")
    return found


def cpt_readings(conn: sqlite3.Connection, cpt_id: int) -> pd.DataFrame:
    """Give the readings of a sounding's trace, in the order they were read.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    cpt_id : int
        The ``cpt_id`` of the sounding.

    Returns
    -------
    pd.DataFrame
        The columns ``depth_m``, ``qc_mpa``, ``fs_mpa`` and ``u2_mpa``; a
        channel that was not measured is empty.
    """
    readings = pd.read_sql_query(
        """
        SELECT depth_m, qc_mpa, fs_mpa, u2_mpa
        FROM cpt_reading
        WHERE cpt_id = ?
        ORDER BY reading_number
        """,
        conn,
        params=(cpt_id,),
    )
    for name in ("qc_mpa", "fs_mpa", "u2_mpa"):
        readings[name] = pd.to_numeric(readings[name], errors="coerce")
    return readings


def velocity_profiles(conn: sqlite3.Connection, record_id: int) -> pd.DataFrame:
    """Give the velocity profiles of a record, in the order of their ids.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    record_id : int
        The ``record_id`` of the record, as ``record`` gives it.

    Returns
    -------
    pd.DataFrame
        One row for each profile, with its word of improved ground (see
        ``_improvement_sql``), the number of its readings and the depths of its
        shallowest top and deepest bottom (the depth of a reading at a point
        is both); empty if the record has none.
    """
    found = pd.read_sql_query(
        f"""
        SELECT v.velocity_profile_id, v.wave_type, v.depth_kind,
            v.sounding_match,
            {_improvement_sql("v", "velocity_profile")} AS improvement,
            v.source_file,
            coalesce(s.reading_count, 0) AS reading_count,
            s.min_depth_m, s.max_depth_m
        FROM velocity_profile v
        JOIN record r ON r.record_id = v.record_id
        LEFT JOIN ({_VELOCITY_SUMMARY_SQL}) s
            ON s.velocity_profile_id = v.velocity_profile_id
        WHERE v.record_id = ?
        ORDER BY v.velocity_profile_id
        """,
        conn,
        params=(record_id,),
    )
    for name in ("min_depth_m", "max_depth_m"):
        found[name] = pd.to_numeric(found[name], errors="coerce")
    return found


def velocity_readings(
    conn: sqlite3.Connection, velocity_profile_id: int
) -> pd.DataFrame:
    """Give the readings of a velocity profile, in the order they were read.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    velocity_profile_id : int
        The ``velocity_profile_id`` of the profile.

    Returns
    -------
    pd.DataFrame
        The columns ``top_depth_m``, ``bottom_depth_m``, ``depth_m``,
        ``velocity_m_per_s``, ``lower_bound_m_per_s`` and
        ``upper_bound_m_per_s``, all float; what a reading does not give is
        empty.
    """
    readings = pd.read_sql_query(
        """
        SELECT top_depth_m, bottom_depth_m, depth_m, velocity_m_per_s,
            lower_bound_m_per_s, upper_bound_m_per_s
        FROM velocity_reading
        WHERE velocity_profile_id = ?
        ORDER BY reading_number
        """,
        conn,
        params=(velocity_profile_id,),
    )
    return readings.apply(pd.to_numeric, errors="coerce").astype(float)


def dilatometers(conn: sqlite3.Connection, record_id: int) -> pd.DataFrame:
    """Give the dilatometer tests of a record, in the order of their ids.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    record_id : int
        The ``record_id`` of the record, as ``record`` gives it.

    Returns
    -------
    pd.DataFrame
        One row for each test, with its word of improved ground (see
        ``_improvement_sql``), the number of its readings and their shallowest
        and deepest depth; empty if the record has none.
    """
    found = pd.read_sql_query(
        f"""
        SELECT d.dilatometer_id, d.sounding_match,
            {_improvement_sql("d", "dilatometer")} AS improvement,
            d.source_file,
            coalesce(s.reading_count, 0) AS reading_count,
            s.min_depth_m, s.max_depth_m,
            d.membrane_calibration_a_kpa, d.membrane_calibration_b_kpa,
            d.measured_gwl_m, d.measured_gwl_kind, d.assumed_gwl_m,
            d.assumed_gwl_kind, d.collapse_depth_m, d.predrill_depth_m
        FROM dilatometer d
        LEFT JOIN ({_DILATOMETER_SUMMARY_SQL}) s
            ON s.dilatometer_id = d.dilatometer_id
        WHERE d.record_id = ?
        ORDER BY d.dilatometer_id
        """,
        conn,
        params=(record_id,),
    )
    # A column with no value at all comes back as plain objects full of None.
    for name in (
        "min_depth_m",
        "max_depth_m",
        "membrane_calibration_a_kpa",
        "membrane_calibration_b_kpa",
        "measured_gwl_m",
        "assumed_gwl_m",
        "collapse_depth_m",
        "predrill_depth_m",
    ):
        found[name] = pd.to_numeric(found[name], errors="coerce")
    return found


def dilatometer_readings(conn: sqlite3.Connection, dilatometer_id: int) -> pd.DataFrame:
    """Give the readings of a dilatometer test, in the order they were read.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    dilatometer_id : int
        The ``dilatometer_id`` of the test.

    Returns
    -------
    pd.DataFrame
        The columns ``depth_m``, ``a_kpa``, ``b_kpa``, ``c_kpa``, ``p0_kpa``,
        ``p1_kpa`` and ``p2_kpa``, all float; what a reading does not give is
        empty.
    """
    readings = pd.read_sql_query(
        """
        SELECT depth_m, a_kpa, b_kpa, c_kpa, p0_kpa, p1_kpa, p2_kpa
        FROM dilatometer_reading
        WHERE dilatometer_id = ?
        ORDER BY reading_number
        """,
        conn,
        params=(dilatometer_id,),
    )
    return readings.apply(pd.to_numeric, errors="coerce").astype(float)


def boreholes(conn: sqlite3.Connection, record_id: int) -> pd.DataFrame:
    """Give the boreholes of a record, in the order of ``borehole_id``.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    record_id : int
        The ``record_id`` of the record, as ``record`` gives it.

    Returns
    -------
    pd.DataFrame
        One row for each borehole; empty if the record has none.
    """
    found = pd.read_sql_query(
        """
        SELECT borehole_id, source_file, source_file_kind, spt_source_file,
            soil_source_file, hammer_efficiency_percent, measured_gwl_m,
            borehole_diameter_mm, casing_diameter_mm
        FROM borehole
        WHERE record_id = ?
        ORDER BY borehole_id
        """,
        conn,
        params=(record_id,),
    )
    # A column with no value at all comes back as plain objects full of None.
    for name in (
        "hammer_efficiency_percent",
        "measured_gwl_m",
        "borehole_diameter_mm",
        "casing_diameter_mm",
    ):
        found[name] = pd.to_numeric(found[name], errors="coerce")
    return found


def spt_tests(conn: sqlite3.Connection, borehole_id: int) -> pd.DataFrame:
    """Give the SPT tests of a borehole, in the order of ``test_number``.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    borehole_id : int
        The ``borehole_id`` of the borehole.

    Returns
    -------
    pd.DataFrame
        One row for each test; empty if the borehole has none. ``n_value`` is
        empty where a test was refused. The three ``..._as_written`` columns
        hold the text of the file, for the download; the page does not show them.
    """
    found = pd.read_sql_query(
        """
        SELECT depth_m, n_value, refusal, main_drive_blows,
            main_drive_penetration_mm, main_as_written, nval_as_written,
            reported_as_written, hammer_efficiency_percent
        FROM spt_test
        WHERE borehole_id = ?
        ORDER BY test_number
        """,
        conn,
        params=(borehole_id,),
    )
    # Whole numbers with gaps are Int64, so that none shows as 12.0.
    for name in ("n_value", "main_drive_blows"):
        found[name] = pd.to_numeric(found[name], errors="coerce").astype("Int64")
    for name in (
        "depth_m",
        "main_drive_penetration_mm",
        "hammer_efficiency_percent",
    ):
        found[name] = pd.to_numeric(found[name], errors="coerce")
    return found


def soil_layers(conn: sqlite3.Connection, borehole_id: int) -> pd.DataFrame:
    """Give the soil layers of a borehole, in the order of ``layer_number``.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    borehole_id : int
        The ``borehole_id`` of the borehole.

    Returns
    -------
    pd.DataFrame
        One row for each layer; empty if the borehole has none. ``soil_types``
        holds the types of the layer in alphabetical order joined by " + ",
        and is empty text where it has none. ``thickness_m`` is empty where the
        layer has no bottom.
    """
    layers = pd.read_sql_query(
        """
        SELECT layer_number, top_depth_m, bottom_depth_m
        FROM soil_layer
        WHERE borehole_id = ?
        ORDER BY layer_number
        """,
        conn,
        params=(borehole_id,),
    )
    types = pd.read_sql_query(
        """
        SELECT layer_number, soil_type
        FROM soil_layer_type
        WHERE borehole_id = ?
        ORDER BY layer_number, soil_type
        """,
        conn,
        params=(borehole_id,),
    )
    joined = types.groupby("layer_number")["soil_type"].agg(" + ".join)
    layers["soil_types"] = layers["layer_number"].map(joined).fillna("")
    layers["bottom_depth_m"] = pd.to_numeric(layers["bottom_depth_m"], errors="coerce")
    layers["thickness_m"] = layers["bottom_depth_m"] - layers["top_depth_m"]
    return layers


def vs30_input(conn: sqlite3.Connection, test_kind: str, test_id: int) -> dict | None:
    """Give what the Vs30 estimates of a test took, or None if there are none.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    test_kind : str
        ``"cpt"`` or ``"borehole"``.
    test_id : int
        The ``cpt_id`` or ``borehole_id`` of the test.

    Returns
    -------
    dict or None
        Every column of ``vs30_input``, with a missing value as None; the
        columns that belong to the other kind of test are None. None where
        the test has no row.
    """
    cursor = conn.execute(
        "SELECT * FROM vs30.vs30_input WHERE test_kind = ? AND test_id = ?",
        (test_kind, test_id),
    )
    row = cursor.fetchone()
    if row is None:
        return None
    return dict(zip([column[0] for column in cursor.description], row))


def vs30_estimates(
    conn: sqlite3.Connection,
    test_kind: str,
    test_id: int,
    foster_2019_vs30: float | None,
) -> pd.DataFrame:
    """Give every Vs30 estimate of a test, with its outcome and its reason.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    test_kind : str
        ``"cpt"`` or ``"borehole"``.
    test_id : int
        The ``cpt_id`` or ``borehole_id`` of the test.
    foster_2019_vs30 : float or None
        The Vs30 of the Foster (2019) model at the record, for the log
        residual; None where the record has no value.

    Returns
    -------
    pd.DataFrame
        A row for every correlation and method, in the order of the table
        ``vs30_method`` (correlation, then method). The columns are
        ``vs_method``, ``vs30_method``, ``outcome``, ``reason``,
        ``vs30_m_per_s``, ``ln_stddev``, ``log_residual`` (the natural log of
        the estimate minus that of Foster's, empty where either is not above
        0), ``profile_top_m``, ``profile_depth_m``, ``largest_gap_m`` and
        ``readings_used``.
    """
    found = pd.read_sql_query(
        """
        SELECT e.vs_method, e.vs30_method, e.outcome, e.reason, e.vs30_m_per_s,
            e.ln_stddev, e.profile_top_m, e.profile_depth_m, e.largest_gap_m,
            e.readings_used
        FROM vs30.vs30_estimate e
        JOIN vs30.vs30_method a ON a.method = e.vs_method
        JOIN vs30.vs30_method b ON b.method = e.vs30_method
        WHERE e.test_kind = ? AND e.test_id = ?
        ORDER BY a.rowid, b.rowid
        """,
        conn,
        params=(test_kind, test_id),
    )
    for name in (
        "vs30_m_per_s",
        "ln_stddev",
        "profile_top_m",
        "profile_depth_m",
        "largest_gap_m",
    ):
        found[name] = pd.to_numeric(found[name], errors="coerce")
    vs30 = found["vs30_m_per_s"]
    foster = np.nan if foster_2019_vs30 is None else float(foster_2019_vs30)
    usable = (vs30 > 0) & (foster > 0)
    # The logarithm is taken only where both values are above 0.
    log_foster = np.log(foster) if foster > 0 else np.nan
    found["log_residual"] = np.log(vs30.where(usable)) - log_foster
    return found


def place_names(conn: sqlite3.Connection) -> dict[str, list[str]]:
    """Give the distinct place names of each level, sorted, without empties.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.

    Returns
    -------
    dict[str, list[str]]
        The keys are ``region``, ``district``, ``city`` and ``suburb``.
    """
    names = {}
    for level in ("region", "district", "city", "suburb"):
        rows = conn.execute(
            f"SELECT DISTINCT {level} FROM context.record_place_name "
            f"WHERE {level} IS NOT NULL ORDER BY {level}"
        )
        names[level] = [row[0] for row in rows]
    return names


def vocabulary(
    conn: sqlite3.Connection, table: str, column: str
) -> list[tuple[str, str]]:
    """Give the words a column of ``curated.db`` may hold, with their meanings.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.
    table : str
        The table the column belongs to, such as ``"cpt"``.
    column : str
        The column, such as ``"termination_class"``.

    Returns
    -------
    list[tuple[str, str]]
        Each word and its meaning, in the order of the word.
    """
    rows = conn.execute(
        "SELECT word, meaning FROM vocabulary "
        "WHERE table_name = ? AND column_name = ? ORDER BY word",
        (table, column),
    )
    return [(word, meaning) for word, meaning in rows]


def vs30_method_table(conn: sqlite3.Connection) -> list[dict]:
    """Give every method of ``vs30_method`` with what is known of it.

    Parameters
    ----------
    conn : sqlite3.Connection
        A connection from ``data.open_data``.

    Returns
    -------
    list[dict]
        One dict for each method, in the order of the table, with the keys
        ``method``, ``kind``, ``citation``, ``checked_against``,
        ``valid_range`` and ``note``.
    """
    cursor = conn.execute(
        "SELECT method, kind, citation, checked_against, valid_range, note "
        "FROM vs30.vs30_method ORDER BY rowid"
    )
    names = [column[0] for column in cursor.description]
    return [dict(zip(names, row, strict=True)) for row in cursor]
