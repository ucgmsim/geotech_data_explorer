"""Check a running preview of the app against the databases it was given.

Usage: python3 check_preview.py ORIGIN --data FOLDER [--app-only]

ORIGIN is the local address of the preview, for example http://127.0.0.1:8058.
FOLDER is the folder of the three databases that the preview reads. The checks
work out from that folder what the pages must say (how many tests of each kind
the map shows, which records to open, which test must have a caution, how many
rows a download has), so they serve every build of the data and not one in
particular. Data without a velocity profile or a dilatometer test is checked
without them, and data without an unmatched test without a caution.

With --app-only the checks leave out what needs the proxy or the production
settings: that the map's answer is compressed (the proxy does it), the
Content-Security-Policy header (the proxy sets it), the request with several
KB of headers (it tests the proxy and the server behind it) and the address
/nzgd without a slash at the end (the proxy gives it to the app as an address
of its own; the development server used for --app-only answers it with a
redirect instead). The app must still
have been given the session cookie settings of the preview, as the checks of
the session look at them.

This file uses nothing but the standard library, so that it runs with the
system's python3 and does not repeat a mistake of the app.
"""

import argparse
import csv
import gzip
import http.client
import io
import json
import re
import sqlite3
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
import zlib
from collections.abc import Callable
from dataclasses import dataclass
from http.cookiejar import CookieJar
from pathlib import Path

# Docker can return before the proxy has opened its listening socket, so the
# first request is tried this many times, this many seconds apart.
WAIT_TRIES = 30
WAIT_SECONDS = 1

# The correlations the map starts with (see docs/data.md).
DEFAULT_CPT_CORRELATION = "andrus_2007_pleistocene"
DEFAULT_SPT_CORRELATION = "brandenberg_2010"
BOORE_METHODS = ("boore_2004", "boore_2011")

# The first lines of the downloads.
READINGS_HEADER = "nzgd_id,cpt_id,source_file,depth_m,qc_mpa,fs_mpa,u2_mpa"
SPT_TESTS_HEADER = (
    "nzgd_id,borehole_id,spt_source_file,depth_m,n_value,refusal,main_drive_blows,"
    "main_drive_penetration_mm,main_as_written,nval_as_written,reported_as_written,"
    "hammer_efficiency_percent"
)
SOIL_LAYERS_HEADER = (
    "nzgd_id,borehole_id,soil_source_file,layer_number,top_depth_m,bottom_depth_m,"
    "soil_types,thickness_m"
)
VELOCITY_READINGS_HEADER = (
    "nzgd_id,velocity_profile_id,source_file,wave_type,sounding_match,caution,"
    "top_depth_m,bottom_depth_m,depth_m,velocity_m_per_s,lower_bound_m_per_s,"
    "upper_bound_m_per_s"
)
DILATOMETER_READINGS_HEADER = (
    "nzgd_id,dilatometer_id,source_file,sounding_match,caution,depth_m,a_kpa,b_kpa,"
    "c_kpa,p0_kpa,p1_kpa,p2_kpa"
)

# The names of the map's layers of velocity profiles and dilatometer tests.
LAYER_NAMES = {
    "velocity_profile": "Velocity profiles",
    "dilatometer": "Dilatometer tests",
}

# Plotly writes these characters of a figure's data as JSON escapes, so that
# the data cannot end the page's script; the checks read them back.
FIGURE_ESCAPES = {"\\u002f": "/", "\\u003c": "<", "\\u003e": ">", "\\u0026": "&"}

PROXIED_HEADERS = {f"X-Preview-Proxied-Header-{i}": "x" * 1000 for i in range(6)}


class FolderError(Exception):
    """The data folder cannot give what the checks need."""


@dataclass(frozen=True)
class Expected:
    """What the pages of the app must say about one folder of databases."""

    build_id: str
    tests: int
    records: int
    with_estimate: dict[str, int]  # by Boore method
    sounding: tuple[int, int]  # nzgd_id and cpt_id
    borehole: tuple[int, int]  # nzgd_id and borehole_id
    readings: int
    spt_tests: int
    soil_layers: int
    velocity_profiles: int
    dilatometers: int
    # None where the folder holds no such test with readings.
    velocity_profile: tuple[int, int] | None  # nzgd_id and velocity_profile_id
    dilatometer: tuple[int, int] | None  # nzgd_id and dilatometer_id
    velocity_readings: int  # 0 where velocity_profile is None
    dilatometer_readings: int  # 0 where dilatometer is None
    # The first test that may belong to another investigation, on a record that
    # is not merged: its kind, nzgd_id and id; None where there is none.
    unmatched: tuple[str, int, int] | None
    # By kind, the velocity profiles and dilatometer tests that the map can
    # place, with or without readings: those with coordinates.
    on_map: dict[str, int]


# The soundings and boreholes of the map: every sounding, and every borehole
# with an SPT test, of a record of NZGD. The map counts its velocity profiles
# and dilatometer tests apart from these.
_TESTS_SQL = """
    SELECT 'cpt' AS kind, c.cpt_id AS id, r.record_id AS record_id
    FROM cpt c JOIN record r ON r.record_id = c.record_id
    WHERE r.source = 'nzgd'
    UNION ALL
    SELECT 'borehole', b.borehole_id, r.record_id
    FROM borehole b JOIN record r ON r.record_id = b.record_id
    WHERE r.source = 'nzgd'
      AND EXISTS (SELECT 1 FROM spt_test s WHERE s.borehole_id = b.borehole_id)
"""

# The first velocity profile or dilatometer test that is unmatched (it may
# belong to another investigation), on a record that is not merged.
_UNMATCHED_SQL = """
    SELECT 'velocity_profile' AS kind, CAST(r.source_record_id AS INTEGER),
        t.velocity_profile_id AS id
    FROM velocity_profile t JOIN record r ON r.record_id = t.record_id
    WHERE r.source = 'nzgd' AND r.merged_into_record_id IS NULL
      AND t.sounding_match = 'unmatched'
    UNION ALL
    SELECT 'dilatometer', CAST(r.source_record_id AS INTEGER), t.dilatometer_id
    FROM dilatometer t JOIN record r ON r.record_id = t.record_id
    WHERE r.source = 'nzgd' AND r.merged_into_record_id IS NULL
      AND t.sounding_match = 'unmatched'
    ORDER BY id LIMIT 1
"""

# A test has a Vs30 where its `direct` estimate or the chosen Boore method's
# estimate of the chosen correlation was made.
_WITH_ESTIMATE_SQL = f"""
    SELECT count(*) FROM ({_TESTS_SQL}) t
    WHERE EXISTS (
        SELECT 1 FROM vs30.vs30_estimate e
        WHERE e.test_kind = t.kind AND e.test_id = t.id
          AND e.outcome = 'estimated' AND e.vs30_m_per_s > 0
          AND e.vs_method = CASE t.kind WHEN 'cpt' THEN ? ELSE ? END
          AND e.vs30_method IN ('direct', ?))
"""


def _open(folder: Path) -> sqlite3.Connection:
    """Open curated.db read-only, with the Vs30 estimates attached to it."""
    conn = sqlite3.connect(f"file:{folder / 'curated.db'}?mode=ro", uri=True)
    conn.execute(
        "ATTACH DATABASE ? AS vs30",
        (f"file:{folder / 'vs30_estimates.db'}?mode=ro",),
    )
    return conn


def _count_of_nzgd(conn: sqlite3.Connection, table: str) -> int:
    """Count the tests of ``table`` that are on a record of NZGD."""
    sql = f"""
        SELECT count(*) FROM {table} t JOIN record r ON r.record_id = t.record_id
        WHERE r.source = 'nzgd'
    """
    return conn.execute(sql).fetchone()[0]


def _count_on_map(conn: sqlite3.Connection, table: str) -> int:
    """Count the tests of ``table`` on a record of NZGD that the map can place."""
    sql = f"""
        SELECT count(*) FROM {table} t JOIN record r ON r.record_id = t.record_id
        WHERE r.source = 'nzgd'
          AND r.latitude BETWEEN -90 AND 90 AND r.longitude BETWEEN -180 AND 180
    """
    return conn.execute(sql).fetchone()[0]


def _first_test(
    conn: sqlite3.Connection, table: str, column: str, rows_table: str
) -> tuple[int, int] | None:
    """Give (nzgd_id, id) of the test of ``table`` with the smallest id that
    has rows in ``rows_table`` (a download has something to count), is on a
    record that is not merged into another (a merged record's page redirects)
    and has a place on the map (the map's link to it is checked). Give None if
    there is no such test.
    """
    sql = f"""
        SELECT CAST(r.source_record_id AS INTEGER), t.{column}
        FROM {table} t JOIN record r ON r.record_id = t.record_id
        WHERE r.source = 'nzgd' AND r.merged_into_record_id IS NULL
          AND r.latitude BETWEEN -90 AND 90 AND r.longitude BETWEEN -180 AND 180
          AND EXISTS (SELECT 1 FROM {rows_table} x WHERE x.{column} = t.{column})
        ORDER BY t.{column} LIMIT 1
    """
    row = conn.execute(sql).fetchone()
    return None if row is None else (row[0], row[1])


def _first_needed_test(
    conn: sqlite3.Connection, table: str, column: str, rows_table: str
) -> tuple[int, int]:
    """Give what ``_first_test`` gives, for a kind of test the folder must hold."""
    found = _first_test(conn, table, column, rows_table)
    if found is None:
        raise FolderError(f"The data folder has no {table} with rows to download.")
    return found


def expected(folder: Path) -> Expected:
    """Work out from the databases in ``folder`` what the pages must say."""
    conn = _open(folder)
    try:
        row = conn.execute("SELECT build_id FROM build_info").fetchone()
        if row is None:
            raise FolderError("The data folder has no row in build_info.")
        build_id = row[0]
        (tests,) = conn.execute(f"SELECT count(*) FROM ({_TESTS_SQL})").fetchone()
        (records,) = conn.execute(
            f"SELECT count(DISTINCT record_id) FROM ({_TESTS_SQL})"
        ).fetchone()
        with_estimate = {
            method: conn.execute(
                _WITH_ESTIMATE_SQL,
                (DEFAULT_CPT_CORRELATION, DEFAULT_SPT_CORRELATION, method),
            ).fetchone()[0]
            for method in BOORE_METHODS
        }
        sounding = _first_needed_test(conn, "cpt", "cpt_id", "cpt_reading")
        borehole = _first_needed_test(conn, "borehole", "borehole_id", "spt_test")
        velocity_profile = _first_test(
            conn, "velocity_profile", "velocity_profile_id", "velocity_reading"
        )
        dilatometer = _first_test(
            conn, "dilatometer", "dilatometer_id", "dilatometer_reading"
        )

        def count(table: str, column: str, test: tuple[int, int] | None) -> int:
            if test is None:
                return 0
            sql = f"SELECT count(*) FROM {table} WHERE {column} = ?"
            return conn.execute(sql, (test[1],)).fetchone()[0]

        return Expected(
            build_id=build_id,
            tests=tests,
            records=records,
            with_estimate=with_estimate,
            sounding=sounding,
            borehole=borehole,
            readings=count("cpt_reading", "cpt_id", sounding),
            spt_tests=count("spt_test", "borehole_id", borehole),
            soil_layers=count("soil_layer", "borehole_id", borehole),
            velocity_profiles=_count_of_nzgd(conn, "velocity_profile"),
            dilatometers=_count_of_nzgd(conn, "dilatometer"),
            velocity_profile=velocity_profile,
            dilatometer=dilatometer,
            velocity_readings=count(
                "velocity_reading", "velocity_profile_id", velocity_profile
            ),
            dilatometer_readings=count(
                "dilatometer_reading", "dilatometer_id", dilatometer
            ),
            unmatched=conn.execute(_UNMATCHED_SQL).fetchone(),
            on_map={
                table: _count_on_map(conn, table)
                for table in ("velocity_profile", "dilatometer")
            },
        )
    finally:
        conn.close()


class NoRedirect(urllib.request.HTTPRedirectHandler):
    """Inspect redirects instead of following them."""

    def redirect_request(
        self,
        req: urllib.request.Request,
        fp: object,
        code: int,
        msg: str,
        headers: object,
        newurl: str,
    ):
        """Return the original redirect response for verification."""
        return


def _require(condition: bool, sentence: str) -> None:
    """Fail the check with ``sentence`` unless ``condition`` holds."""
    if not condition:
        raise AssertionError(sentence)


class Preview:
    """The preview at one origin, asked with a client that keeps its cookies."""

    def __init__(self, origin: str) -> None:
        """Make a client for the preview at ``origin``."""
        self.origin = origin.rstrip("/")
        self.cookies = CookieJar()
        self.client = urllib.request.build_opener(
            urllib.request.ProxyHandler({}),
            urllib.request.HTTPCookieProcessor(self.cookies),
            NoRedirect(),
        )

    def fetch(
        self,
        path: str,
        *,
        status: int = 200,
        form: dict | None = None,
        body: bytes | None = None,
        headers: dict | None = None,
        decompress: bool = True,
    ) -> tuple[bytes, object]:
        """Ask for ``path``; fail unless the answer has ``status``.

        Give the (decoded) body and the headers of the answer.
        """
        data = urllib.parse.urlencode(form).encode() if form is not None else body
        request = urllib.request.Request(
            self.origin + path,
            data=data,
            headers={"Accept-Encoding": "gzip", **(headers or {})},
        )
        try:
            response = self.client.open(request, timeout=60)
        except urllib.error.HTTPError as error:
            response = error
        with response:
            content = response.read()
            _require(
                response.status == status,
                f"{path} answered {response.status}, expected {status}",
            )
            if decompress and response.headers.get("Content-Encoding") == "gzip":
                content = gzip.decompress(content)
            return content, response.headers

    def text(self, path: str, **options: object) -> str:
        """Give the body of the answer to ``path`` as text."""
        return self.fetch(path, **options)[0].decode()


def _shown_count(text: str) -> tuple[int, int] | None:
    """Give (soundings and boreholes, records) of 'Showing N soundings and
    boreholes from M NZGD records'."""
    found = re.search(
        r"Showing (\d+) soundings and boreholes from (\d+) NZGD records", text
    )
    return (int(found[1]), int(found[2])) if found else None


def _with_estimate_shown(text: str) -> int | None:
    found = re.search(r"(\d+) with a Vs30 estimate", text)
    return int(found[1]) if found else None


def _others_shown(text: str) -> tuple[int, int] | None:
    """Give (velocity profiles, dilatometer tests) of 'Also shown, without a
    Vs30 estimate: N velocity profiles and M dilatometer tests.'"""
    found = re.search(
        r"Also shown, without a Vs30 estimate: (\d+) velocity profiles? "
        r"and (\d+) dilatometer tests?\.",
        text,
    )
    return (int(found[1]), int(found[2])) if found else None


def _figure_text(text: str) -> str:
    """Give ``text`` with Plotly's JSON escapes turned back into characters."""
    for escape, character in FIGURE_ESCAPES.items():
        text = text.replace(escape, character)
    return text


def _section(text: str, anchor: str) -> str:
    """Give the section of a test on a record page: from its anchor to the end
    of its section element."""
    start = text.index(f'id="{anchor}"')
    end = text.find("</section>", start)
    return text[start:] if end == -1 else text[start:end]


def check_health(preview: Preview, want: Expected) -> None:
    """/nzgd/health answers the build id of the data."""
    answer = json.loads(preview.text("/nzgd/health"))
    _require(isinstance(answer, dict), "/nzgd/health answers something but an object")
    build_id = answer.get("build_id")
    _require(
        build_id == want.build_id,
        f"the preview reads build {build_id}, the data folder is build {want.build_id}",
    )


def check_map_counts(preview: Preview, want: Expected) -> None:
    """The map counts its tests of each kind and its records, for each choice."""
    text = preview.text("/nzgd/")
    shown = _shown_count(text)
    _require(
        shown is not None,
        "the map says nothing of how many soundings and boreholes it shows",
    )
    _require(
        shown[0] == want.tests,
        f"the map shows {shown[0]} soundings and boreholes, expected {want.tests}",
    )
    _require(
        shown[1] == want.records,
        f"the map shows {shown[1]} NZGD records, expected {want.records}",
    )
    others = _others_shown(text)
    _require(
        others is not None,
        "the map says nothing of how many velocity profiles and dilatometer tests "
        "it shows",
    )
    _require(
        others[0] == want.velocity_profiles,
        f"the map shows {others[0]} velocity profiles, "
        f"expected {want.velocity_profiles}",
    )
    _require(
        others[1] == want.dilatometers,
        f"the map shows {others[1]} dilatometer tests, expected {want.dilatometers}",
    )
    for method in BOORE_METHODS:
        suffix = "" if method == BOORE_METHODS[0] else f"?vs30_correlation={method}"
        text = preview.text("/nzgd/" + suffix)
        shown = _with_estimate_shown(text)
        _require(
            shown == want.with_estimate[method],
            f"the map with {method} shows {shown} soundings and boreholes with a "
            f"Vs30 estimate, expected {want.with_estimate[method]}",
        )
    text = preview.text("/nzgd/?vs30_availability=available")
    shown = _shown_count(text)
    _require(
        shown is not None and shown[0] == want.with_estimate["boore_2004"],
        f"the map of tests with an estimate shows "
        f"{shown[0] if shown else 'no count of'} soundings and boreholes, "
        f"expected {want.with_estimate['boore_2004']}",
    )


def check_map_layers(preview: Preview, want: Expected) -> None:
    """The map has a layer of each kind of the other tests, with a link to the first of each."""
    text = _figure_text(preview.text("/nzgd/"))
    for kind, test in (
        ("velocity_profile", want.velocity_profile),
        ("dilatometer", want.dilatometer),
    ):
        # A layer is drawn where the map can place a test of the kind, with
        # or without readings.
        name = LAYER_NAMES[kind]
        _require(
            want.on_map[kind] == 0 or f'"name":"{name}"' in text,
            f"the map has no layer {name}",
        )
        if test is not None:
            nzgd_id, test_id = test
            link = f"/record/{nzgd_id}#{kind}-{test_id}"
            _require(link in text, f"the map has no link {link}")


def check_record_pages(preview: Preview, want: Expected) -> None:
    """The record page of a test of each kind has its section and its plot; unknown ones do not."""
    for kind, test in (
        ("cpt", want.sounding),
        ("borehole", want.borehole),
        ("velocity_profile", want.velocity_profile),
        ("dilatometer", want.dilatometer),
    ):
        if test is None:
            continue
        nzgd_id, test_id = test
        text = preview.text(f"/nzgd/record/{nzgd_id}")
        for element in (f'id="{kind}-{test_id}"', f'id="{kind}-{test_id}-plot"'):
            _require(element in text, f"the page of record {nzgd_id} has no {element}")
    preview.fetch("/nzgd/record/999999999", status=404)
    preview.fetch("/nzgd/cpt/CPT_1", status=404)


def check_caution(preview: Preview, want: Expected) -> None:
    """The first test that may belong to another investigation is cautioned on its page."""
    if want.unmatched is None:
        return
    kind, nzgd_id, test_id = want.unmatched
    anchor = f"{kind}-{test_id}"
    text = preview.text(f"/nzgd/record/{nzgd_id}")
    _require(
        f'id="{anchor}"' in text, f'the page of record {nzgd_id} has no id="{anchor}"'
    )
    _require(
        'class="caution"' in _section(text, anchor),
        f"the section {anchor} of record {nzgd_id} has no caution",
    )


def check_downloads(preview: Preview, want: Expected) -> None:
    """The downloads are CSV with the agreed header and every row."""
    sounding_id, cpt_id = want.sounding
    borehole_id, bh_id = want.borehole
    downloads = [
        (
            f"/nzgd/record/{sounding_id}/cpt/{cpt_id}/readings.csv",
            READINGS_HEADER,
            want.readings,
        ),
        (
            f"/nzgd/record/{borehole_id}/borehole/{bh_id}/spt_tests.csv",
            SPT_TESTS_HEADER,
            want.spt_tests,
        ),
        (
            f"/nzgd/record/{borehole_id}/borehole/{bh_id}/soil_layers.csv",
            SOIL_LAYERS_HEADER,
            want.soil_layers,
        ),
    ]
    if want.velocity_profile is not None:
        nzgd_id, profile_id = want.velocity_profile
        downloads.append(
            (
                f"/nzgd/record/{nzgd_id}/velocity_profile/{profile_id}/readings.csv",
                VELOCITY_READINGS_HEADER,
                want.velocity_readings,
            )
        )
    if want.dilatometer is not None:
        nzgd_id, dilatometer_id = want.dilatometer
        downloads.append(
            (
                f"/nzgd/record/{nzgd_id}/dilatometer/{dilatometer_id}/readings.csv",
                DILATOMETER_READINGS_HEADER,
                want.dilatometer_readings,
            )
        )
    for path, header, rows in downloads:
        body, headers = preview.fetch(path)
        kind = headers.get_content_type()
        _require(kind == "text/csv", f"{path} is {kind}, expected text/csv")
        lines = body.decode().splitlines()
        _require(
            lines[:1] == [header],
            f"{path} starts with {lines[:1]}, expected {[header]}",
        )
        got = len(list(csv.reader(io.StringIO(body.decode())))) - 1
        _require(got == rows, f"{path} has {got} rows, expected {rows}")


def check_help_and_validation(preview: Preview, want: Expected) -> None:
    """The help page has the Vs30 methods; the filter check names a bad field."""
    text = preview.text("/nzgd/query_help")
    _require('id="vs30-methods"' in text, 'the help page has no id="vs30-methods"')
    text = preview.text("/nzgd/validate?query=nope%20%3E%201")
    _require(
        "Unknown field: nope" in text,
        "the filter check does not say 'Unknown field: nope'",
    )


def check_assets(preview: Preview, want: Expected) -> None:
    """The scripts and styles are served; the almond stylesheet is pinned."""
    page = preview.text("/nzgd/")
    plotly = re.search(r'src="(/nzgd/assets/plotly-[^"]+\.js)"', page)
    _require(plotly is not None, "the map page has no link to the Plotly script")
    for path in (plotly[1], "/nzgd/static/htmx.min.js.gz", "/nzgd/static/styles.css"):
        body, _ = preview.fetch(path)
        _require(len(body) > 0, f"{path} is empty")
    almond = re.search(r"<link[^>]*almond[^>]*>", page)
    _require(almond is not None, "the map page has no link to the almond stylesheet")
    _require(
        'integrity="sha384-' in almond[0] and 'crossorigin="anonymous"' in almond[0],
        "the link to the almond stylesheet has no integrity and crossorigin",
    )


def check_geonet_session(preview: Preview, want: Expected) -> None:
    """Upload, toggle and reset of the GeoNet stations keep to the session."""
    nzgd_id = want.sounding[0]
    selection = f"/nzgd/?query=nzgd_id%3D%3D{nzgd_id}&vs30_availability=all"
    boundary = "nzgd-preview-upload"
    upload = (
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="return_to"\r\n\r\n'
        f"{selection}\r\n"
        f"--{boundary}\r\n"
        'Content-Disposition: form-data; name="geonet_file"; filename="stations.ll"\r\n'
        "Content-Type: text/plain\r\n\r\n"
        "172.6 -43.5 PREVIEW_UPLOADED_STATION\n\r\n"
        f"--{boundary}--\r\n"
    ).encode()
    _, headers = preview.fetch(
        "/nzgd/upload_geonet",
        status=302,
        body=upload,
        headers={"Content-Type": f"multipart/form-data; boundary={boundary}"},
    )
    _require(
        headers["Location"] == selection,
        f"the upload went to {headers['Location']}, expected {selection}",
    )
    _require(
        "PREVIEW_UPLOADED_STATION" in preview.text(selection),
        "the uploaded station is not on the map",
    )
    _, headers = preview.fetch(
        "/nzgd/clear_geonet", status=302, form={"return_to": selection}
    )
    _require(headers["Location"] == selection, "the reset did not return to the map")
    _require(
        "PREVIEW_UPLOADED_STATION" not in preview.text(selection),
        "the uploaded station is still on the map after the reset",
    )
    _, headers = preview.fetch(
        "/nzgd/toggle_geonet_visibility", status=302, form={"return_to": selection}
    )
    _require(headers["Location"] == selection, "the toggle did not return to the map")
    _require(
        "SHOW GEONET STATIONS" in preview.text(selection),
        "the stations are not hidden after the toggle",
    )


def check_session_cookie(preview: Preview, want: Expected) -> None:
    """The session cookie is named nzgd_session and kept to /nzgd."""
    cookies = [(c.name, c.path) for c in preview.cookies]
    _require(
        ("nzgd_session", "/nzgd") in cookies,
        f"no session cookie nzgd_session on /nzgd, the cookies are {cookies}",
    )


def check_compression(preview: Preview, want: Expected) -> None:
    """The map is compressed when gzip is asked for, and sets its security policy."""
    _, headers = preview.fetch("/nzgd", decompress=False)
    encoding = headers.get("Content-Encoding")
    _require(encoding == "gzip", f"the map was sent with encoding {encoding}, not gzip")
    policy = headers.get("Content-Security-Policy", "")
    _require(
        "script-src" in policy,
        "the map has no script-src in its Content-Security-Policy",
    )


def check_address_without_slash(preview: Preview, want: Expected) -> None:
    """The address /nzgd, without a slash, shows the same map as /nzgd/."""
    with_slash = _shown_count(preview.text("/nzgd/"))
    without = _shown_count(preview.text("/nzgd"))
    _require(
        without is not None and without == with_slash,
        f"/nzgd shows {without} (soundings and boreholes, records), "
        f"/nzgd/ shows {with_slash}",
    )


def check_many_headers(preview: Preview, want: Expected) -> None:
    """A request with several KB of headers is answered as one without them."""
    path = "/nzgd/?query=max_depth_m+%3E+3&vs30_availability=all"
    plain = _shown_count(preview.text(path))
    loaded = _shown_count(preview.text(path, headers=PROXIED_HEADERS))
    _require(
        plain is not None and plain == loaded,
        f"with many headers the map shows {loaded}, without them {plain}",
    )
    preview.fetch("/nzgd/validate?query=max_depth_m%20%3E%203", headers=PROXIED_HEADERS)


Check = Callable[[Preview, Expected], None]
# Each check, and whether it needs the proxy or the production settings.
CHECKS: list[tuple[Check, bool]] = [
    (check_health, False),
    (check_map_counts, False),
    (check_record_pages, False),
    (check_caution, False),
    (check_map_layers, False),
    (check_downloads, False),
    (check_help_and_validation, False),
    (check_assets, False),
    (check_geonet_session, False),
    (check_session_cookie, False),
    (check_address_without_slash, True),
    (check_compression, True),
    (check_many_headers, True),
]


def _wait_for_server(preview: Preview) -> None:
    """Ask the help page until the server answers, as the proxy may be late."""
    for attempt in range(WAIT_TRIES):
        try:
            preview.fetch("/nzgd/query_help")
            return
        except (OSError, http.client.HTTPException):
            if attempt == WAIT_TRIES - 1:
                raise
            time.sleep(WAIT_SECONDS)


def main(argv: list[str] | None = None) -> int:
    """Run the checks; give 0 if all pass, else print the first failure and give 1."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("origin", help="local origin, e.g. http://127.0.0.1:8058")
    parser.add_argument("--data", required=True, type=Path, help="the data folder")
    parser.add_argument(
        "--app-only", action="store_true", help="leave out what needs the proxy"
    )
    args = parser.parse_args(argv)

    address = urllib.parse.urlsplit(args.origin)
    if address.scheme != "http" or address.hostname not in {
        "localhost",
        "127.0.0.1",
        "::1",
    }:
        print("Run preview checks against a local HTTP origin only.", file=sys.stderr)
        return 1
    try:
        want = expected(args.data)
    except (sqlite3.Error, FolderError) as error:
        print(f"Cannot read the data folder {args.data}: {error}", file=sys.stderr)
        return 1
    preview = Preview(args.origin)
    try:
        _wait_for_server(preview)
        for check, needs_proxy in CHECKS:
            if needs_proxy and args.app_only:
                continue
            try:
                check(preview, want)
            except (ValueError, EOFError, zlib.error) as error:
                # An answer that is not JSON, not UTF-8 or a cut-off gzip.
                print(
                    f"FAIL the preview's answer could not be read in the check "
                    f"'{check.__doc__}': {error}",
                    file=sys.stderr,
                )
                return 1
            print(f"PASS {check.__doc__}")
    except (OSError, http.client.HTTPException) as error:
        words = error.reason if isinstance(error, urllib.error.URLError) else error
        print(
            f"Cannot reach the preview at {args.origin}: {words}",
            file=sys.stderr,
        )
        return 1
    except AssertionError as error:
        print(f"FAIL {error}", file=sys.stderr)
        return 1
    print(f"All preview checks passed for build {want.build_id}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
