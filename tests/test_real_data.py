"""Check the app once against a folder of real databases, on request.

The tests are skipped unless the environment variable GEOTECH_REAL_DATA_DIR
names the folder. The real data holds text that must not be shown, so these
tests print and assert counts, ids and timings only. Never put a value of a
text column into an assert: work it out as a bool or a count on a line of its
own and assert that.
"""

import html
import os
import sqlite3
import subprocess
import sys
import time
from collections.abc import Iterator
from pathlib import Path

import markupsafe
import pandas as pd
import pytest
from flask import Flask
from flask.testing import FlaskClient
from visible_text import printed_missing_words

from geotech_data_explorer import constants, create_app, data, queries

ROOT = Path(__file__).resolve().parents[1]
FOLDER = os.environ.get("GEOTECH_REAL_DATA_DIR")
BUILD_OF_RECORD = "2026-12-11T10:58:11Z-cc80f21"
# Counted by SQL from the build of record: (soundings, boreholes) with an estimate.
COUNTS_OF_RECORD = {"boore_2004": (35567, 8247), "boore_2011": (47661, 9941)}

pytestmark = pytest.mark.skipif(
    not FOLDER, reason="GEOTECH_REAL_DATA_DIR does not name a folder"
)

DEFAULTS = (
    constants.default_cpt_to_vs_correlation,
    constants.default_spt_to_vs_correlation,
    constants.default_vs_to_vs30_correlation,
)
MISSING_WORDS = ("nan", "None", "NaT", "<NA>")


@pytest.fixture(scope="module")
def folder() -> Path:
    assert FOLDER is not None
    return Path(FOLDER)


@pytest.fixture(scope="module")
def conn(folder: Path) -> Iterator[sqlite3.Connection]:
    with data.open_data(folder) as connection:
        yield connection


@pytest.fixture(scope="module")
def real_client(folder: Path, tmp_path_factory: pytest.TempPathFactory) -> FlaskClient:
    app: Flask = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "real-data-check",
            "DATA_DIR": str(folder),
            "GEONET_STATIONS_PATH": None,
        },
        instance_path=str(tmp_path_factory.mktemp("instance")),
    )
    return app.test_client()


@pytest.fixture(scope="module")
def tests_on_map(conn: sqlite3.Connection) -> pd.DataFrame:
    return queries.map_tests(conn, *DEFAULTS)


@pytest.fixture(scope="module")
def map_page(real_client: FlaskClient) -> bytes:
    started = time.perf_counter()
    response = real_client.get("/")
    seconds = time.perf_counter() - started
    print(
        f"\nmap page: status {response.status_code}, "
        f"{len(response.data)} bytes, {seconds:.1f} s"
    )
    return response.data


def _count(conn: sqlite3.Connection, sql: str, *params: str) -> int:
    return conn.execute(sql, params).fetchone()[0]


def _with_estimate(conn: sqlite3.Connection, kind: str, boore_method: str) -> int:
    """Count the tests of one kind that have an estimate, straight from SQL."""
    if kind == "cpt":
        tests = (
            "SELECT c.cpt_id AS id FROM cpt c JOIN record r "
            "ON r.record_id = c.record_id WHERE r.source = 'nzgd'"
        )
        correlation = constants.default_cpt_to_vs_correlation
    else:
        tests = (
            "SELECT b.borehole_id AS id FROM borehole b JOIN record r "
            "ON r.record_id = b.record_id WHERE r.source = 'nzgd' "
            "AND EXISTS (SELECT 1 FROM spt_test s WHERE s.borehole_id = b.borehole_id)"
        )
        correlation = constants.default_spt_to_vs_correlation
    return _count(
        conn,
        f"""
        SELECT count(*) FROM ({tests}) t
        WHERE EXISTS (
            SELECT 1 FROM vs30.vs30_estimate e
            WHERE e.test_kind = ? AND e.test_id = t.id AND e.outcome = 'estimated'
              AND e.vs_method = ? AND e.vs30_method IN ('direct', ?)
              AND e.vs30_m_per_s > 0)
        """,
        kind,
        correlation,
        boore_method,
    )


def test_the_folder_is_accepted(folder: Path) -> None:
    build = data.check_data_dir(folder)
    print(f"\nbuild {build.build_id}")


def test_the_map_has_every_sounding_and_every_borehole_with_an_spt_test(
    conn: sqlite3.Connection, tests_on_map: pd.DataFrame
) -> None:
    soundings = _count(conn, "SELECT count(*) FROM cpt")
    boreholes = _count(
        conn,
        "SELECT count(DISTINCT borehole_id) FROM spt_test",
    )
    expected = soundings + boreholes
    found = len(tests_on_map)
    print(f"\nmap tests: {found}; soundings {soundings}, boreholes {boreholes}")
    assert found == expected
    pairs = tests_on_map[["type_prefix", "test_id"]].drop_duplicates()
    assert len(pairs) == found


@pytest.mark.parametrize("boore_method", queries.BOORE_METHODS)
def test_the_estimate_counts_agree_with_sql(
    conn: sqlite3.Connection, boore_method: str, folder: Path
) -> None:
    tests = queries.map_tests(conn, *DEFAULTS[:2], boore_method)
    by_map = {
        prefix: int(
            tests[(tests["type_prefix"] == prefix) & tests["vs30_available"]].shape[0]
        )
        for prefix in ("CPT", "BH")
    }
    by_sql = {
        "CPT": _with_estimate(conn, "cpt", boore_method),
        "BH": _with_estimate(conn, "borehole", boore_method),
    }
    print(f"\n{boore_method}: map {by_map}, sql {by_sql}")
    agree = by_map == by_sql
    assert agree, "the map and SQL count different tests with an estimate"

    if data.check_data_dir(folder).build_id != BUILD_OF_RECORD:
        pytest.skip("the four acceptance numbers are those of another build")
    soundings, boreholes = COUNTS_OF_RECORD[boore_method]
    assert by_sql["CPT"] == soundings
    assert by_sql["BH"] == boreholes


def test_the_map_page_shows_the_count(
    map_page: bytes, tests_on_map: pd.DataFrame
) -> None:
    assert len(map_page) > 0
    shown = f"Showing {len(tests_on_map)} soundings and boreholes".encode()
    found = shown in map_page
    assert found, "the map page does not give the count of tests"


def _first_record_with(conn: sqlite3.Connection, table: str) -> tuple[int, int, int]:
    """Give (nzgd_id, record_id, test id) of the first test of ``table`` that
    is on a record that is not merged into another."""
    id_column = "cpt_id" if table == "cpt" else "borehole_id"
    row = conn.execute(
        f"""
        SELECT CAST(r.source_record_id AS INTEGER), r.record_id, t.{id_column}
        FROM {table} t JOIN record r ON r.record_id = t.record_id
        WHERE r.source = 'nzgd' AND r.merged_into_record_id IS NULL
        ORDER BY t.{id_column} LIMIT 1
        """
    ).fetchone()
    return row


def _asked(client: FlaskClient, path: str) -> bytes:
    started = time.perf_counter()
    response = client.get(path)
    seconds = time.perf_counter() - started
    kind = (
        path.rsplit("/", 1)[-1] if "/cpt/" in path or "/borehole/" in path else "record"
    )
    print(f"\n{kind} page or download: status {response.status_code}, {seconds:.2f} s")
    status = response.status_code
    assert status == 200
    return response.data


def _no_missing_words(page: bytes) -> None:
    words = printed_missing_words(page.decode("utf-8"))
    found = len(words)
    assert found == 0, "a word of a missing value is on the page"


# The columns of a sounding whose text the app must never show.
HIDDEN_CPT_COLUMNS = ("source_sheet", "source_location", "termination_as_written")
# A text of one or two characters (the databases hold "0" as the sheet of every
# file read as text) is found inside any page, so it proves nothing.
MIN_HIDDEN_TEXT_LENGTH = 4


def _first_sounding_with_hidden_text(
    conn: sqlite3.Connection,
) -> tuple[int, int, int] | None:
    """Give (nzgd_id, record_id, cpt_id) of the first sounding that has a text,
    of at least MIN_HIDDEN_TEXT_LENGTH characters, that is never shown and is on a
    record that is not merged into another."""
    has_text = " OR ".join(
        f"length(coalesce(c.{name}, '')) >= {MIN_HIDDEN_TEXT_LENGTH}"
        for name in HIDDEN_CPT_COLUMNS
    )
    return conn.execute(
        f"""
        SELECT CAST(r.source_record_id AS INTEGER), r.record_id, c.cpt_id
        FROM cpt c JOIN record r ON r.record_id = c.record_id
        WHERE r.source = 'nzgd' AND r.merged_into_record_id IS NULL
          AND ({has_text})
        ORDER BY c.cpt_id LIMIT 1
        """
    ).fetchone()


def test_a_sounding_and_its_downloads(
    conn: sqlite3.Connection, real_client: FlaskClient
) -> None:
    found = _first_sounding_with_hidden_text(conn)
    if found is None:
        pytest.skip("no sounding of the databases has a text that is never shown")
    nzgd_id, record_id, cpt_id = found
    print(f"\nsounding: nzgd_id {nzgd_id}, cpt_id {cpt_id}")
    page = _asked(real_client, f"/record/{nzgd_id}")
    readings = _asked(real_client, f"/record/{nzgd_id}/cpt/{cpt_id}/readings.csv")
    _no_missing_words(page)

    # The texts the app must never show, taken from the soundings of the record.
    rows = conn.execute(
        f"SELECT {', '.join(HIDDEN_CPT_COLUMNS)} FROM cpt WHERE record_id = ?",
        (record_id,),
    ).fetchall()
    held = 0
    for row in rows:
        for text in row:
            if not text or len(text) < MIN_HIDDEN_TEXT_LENGTH:
                continue
            held += 1
            # As written, and as either escape writes it: html.escape writes '
            # as &#x27;, Jinja (markupsafe) as &#39;.
            forms = (text, html.escape(text), str(markupsafe.escape(text)))
            for shown in (page, readings):
                body = shown.decode("utf-8")
                leaked = any(form in body for form in forms)
                assert not leaked, "a hidden source text reached a page or download"
    print(f"\nhidden texts compared: {held}")
    assert held > 0, "the sounding has no hidden text to compare"


def test_a_borehole_and_its_downloads(
    conn: sqlite3.Connection, real_client: FlaskClient
) -> None:
    nzgd_id, _record_id, borehole_id = _first_record_with(conn, "borehole")
    print(f"\nborehole: nzgd_id {nzgd_id}, borehole_id {borehole_id}")
    page = _asked(real_client, f"/record/{nzgd_id}")
    spt = _asked(real_client, f"/record/{nzgd_id}/borehole/{borehole_id}/spt_tests.csv")
    layers = _asked(
        real_client, f"/record/{nzgd_id}/borehole/{borehole_id}/soil_layers.csv"
    )
    _no_missing_words(page)
    assert len(spt) > 0 and len(layers) > 0


def test_the_check_command_renders_the_pages(folder: Path) -> None:
    done = subprocess.run(
        [
            sys.executable,
            "-m",
            "geotech_data_explorer.check_data",
            str(folder),
            "--render",
        ],
        cwd=ROOT,
        capture_output=True,
        check=False,
    )
    code = done.returncode
    assert code == 0, "the check command failed"
